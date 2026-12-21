# TickFlow transparent-window residue check (Windows only).
#
# The clock window is a layered (transparent) window whose visible region is
# managed with SetWindowRgn, and the face is a GPU canvas inside a CSS
# transform. When the region or the canvas raster changes, the compositor can
# keep a stale tile, which shows up as a pale band above the digits.
#
# This script drives the real app. Set TICKFLOW_SELFTEST=1 so the app keeps
# resizing / re-theming itself (and restores the original look every round),
# grabs the clock window with PrintWindow and flags any long horizontal run of
# non-transparent pixels that is not part of the glyphs.
#
#   powershell -ExecutionPolicy Bypass -File scripts\check_white_band.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\check_white_band.ps1 -Seconds 40
#
# ASCII only on purpose: PowerShell 5.1 parses .ps1 as ANSI without a BOM.
param(
  [int]$Seconds = 14,
  [int]$IntervalMs = 180,
  [int]$MinRun = 100,
  [string]$Out = "$PSScriptRoot\..\verify-output\white-band"
)

$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies 'System.Drawing' @"
using System;
using System.Runtime.InteropServices;
public class BandKit {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Explicit)] public struct INPUTUNION {
    [FieldOffset(0)] public MOUSEINPUT mi;
  }
  [StructLayout(LayoutKind.Sequential)] public struct INPUT { public uint type; public INPUTUNION u; }
  [DllImport("user32.dll")] public static extern int GetWindowRgnBox(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern int GetWindowLongW(IntPtr h, int index);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int X, int Y, int cx, int cy, uint flags);
  [DllImport("user32.dll")] public static extern uint SendInput(uint n, INPUT[] p, int size);
  [DllImport("user32.dll")] public static extern int GetSystemMetrics(int index);

  const uint MOVE = 0x0001, ABS = 0x8000, LDOWN = 0x0002, LUP = 0x0004, RDOWN = 0x0008, RUP = 0x0010;

  static void Abs(int x, int y, uint extra) {
    int vx = GetSystemMetrics(76), vy = GetSystemMetrics(77), vw = GetSystemMetrics(78), vh = GetSystemMetrics(79);
    var inp = new INPUT { type = 0 };
    inp.u.mi.dx = (int)((x - vx) * 65535L / Math.Max(1, vw - 1));
    inp.u.mi.dy = (int)((y - vy) * 65535L / Math.Max(1, vh - 1));
    inp.u.mi.dwFlags = MOVE | ABS | extra;
    SendInput(1, new[] { inp }, Marshal.SizeOf(typeof(INPUT)));
  }
  public static void RightClick(int x, int y) { Abs(x, y, 0); System.Threading.Thread.Sleep(40); Abs(x, y, RDOWN); System.Threading.Thread.Sleep(70); Abs(x, y, RUP); }
  public static void LeftClick(int x, int y) { Abs(x, y, 0); System.Threading.Thread.Sleep(40); Abs(x, y, LDOWN); System.Threading.Thread.Sleep(70); Abs(x, y, LUP); }

  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  public delegate bool EnumProc(IntPtr h, IntPtr p);
  // The process also owns a 16x16 tray/shadow helper window, so pick the
  // largest visible top level window instead of trusting MainWindowHandle.
  public static IntPtr BiggestVisible(uint pidWant) {
    IntPtr best = IntPtr.Zero; long bestArea = 0;
    EnumWindows((h, p) => {
      uint pid; GetWindowThreadProcessId(h, out pid);
      if (pid == pidWant && IsWindowVisible(h)) {
        RECT r; GetWindowRect(h, out r);
        long area = (long)(r.Right - r.Left) * (r.Bottom - r.Top);
        if (area > bestArea) { bestArea = area; best = h; }
      }
      return true;
    }, IntPtr.Zero);
    return best;
  }
  public static bool Shot(IntPtr h, string path) {
    RECT r; GetWindowRect(h, out r);
    int w = r.Right - r.Left, ht = r.Bottom - r.Top;
    if (w <= 0 || ht <= 0) return false;
    using (var bmp = new System.Drawing.Bitmap(w, ht))
    using (var g = System.Drawing.Graphics.FromImage(bmp)) {
      var dc = g.GetHdc();
      bool ok = PrintWindow(h, dc, 2);
      g.ReleaseHdc(dc);
      bmp.Save(path, System.Drawing.Imaging.ImageFormat.Png);
      return ok;
    }
  }
}
"@

function Get-ClockWindow {
  $p = Get-Process -Name TickFlow -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $p) { return [IntPtr]::Zero }
  return [BandKit]::BiggestVisible([uint32]$p.Id)
}

# A band = a row holding a LONG CONTIGUOUS run of non-transparent pixels.
# The artifact seen in the wild was ~240px wide inside an 800px window, i.e.
# only ~30% of the row, so a whole-row continuity test would miss it.
# Glyph strokes are far shorter than the threshold, so they never trigger.
function Get-BandRows([string]$Path, [int]$MinRun = 100) {
  $img = [System.Drawing.Bitmap]::FromFile($Path)
  $rows = @()
  # At 200% and high DPI even a legitimate horizontal stroke exceeds 100 px.
  # A single glyph never covers a quarter of the native window.
  $MinRun = [Math]::Max([int]$MinRun, [int]($img.Width / 4))
  for ($y = 0; $y -lt $img.Height; $y++) {
    $run = 0; $best = 0; $bestX0 = -1; $curX0 = -1; $bestCol = $null; $curCol = $null
    for ($x = 0; $x -lt $img.Width; $x++) {
      $c = $img.GetPixel($x, $y)
      if ($c.R + $c.G + $c.B -gt 24) {
        if ($run -eq 0) { $curX0 = $x; $curCol = $c }
        $run++
        if ($run -gt $best) { $best = $run; $bestX0 = $curX0; $bestCol = $curCol }
      } else { $run = 0 }
    }
    if ($best -ge $MinRun) {
      $rows += [pscustomobject]@{ y = $y; run = $best; x0 = $bestX0; x1 = $bestX0 + $best - 1;
        rgb = ('{0:x2}{1:x2}{2:x2}' -f $bestCol.R, $bestCol.G, $bestCol.B) }
    }
  }
  $img.Dispose()
  return $rows
}

# Locate the clock's own right-click menu (a flat dark panel) in a capture.
function Find-MenuPanel([string]$Path) {
  $img = [System.Drawing.Bitmap]::FromFile($Path)
  $minX = 99999; $minY = 99999; $maxX = -1; $maxY = -1; $hits = 0
  for ($y = 0; $y -lt $img.Height; $y++) {
    for ($x = 0; $x -lt $img.Width; $x++) {
      $c = $img.GetPixel($x, $y)
      if ($c.R -ge 18 -and $c.R -le 70 -and [math]::Abs($c.R - $c.G) -le 6 -and [math]::Abs($c.G - $c.B) -le 6) {
        $hits++
        if ($x -lt $minX) { $minX = $x }; if ($x -gt $maxX) { $maxX = $x }
        if ($y -lt $minY) { $minY = $y }; if ($y -gt $maxY) { $maxY = $y }
      }
    }
  }
  $img.Dispose()
  if ($hits -lt 2000) { return $null }
  return [pscustomobject]@{ X0 = $minX; Y0 = $minY; X1 = $maxX; Y1 = $maxY }
}

if (-not (Test-Path $Out)) { New-Item -ItemType Directory -Force -Path $Out | Out-Null }
$Out = [System.IO.Path]::GetFullPath($Out)
$exe = Join-Path $PSScriptRoot '..\target\release\TickFlow.exe'
if (-not (Test-Path $exe)) { Write-Output ("FAIL: exe not built: $exe"); exit 2 }
$config = Join-Path $env:APPDATA 'TickFlow\config.json'

Get-Process -Name TickFlow -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
$cfgRaw = Get-Content $config -Raw
$cfgObj = $cfgRaw | ConvertFrom-Json
$before = $cfgObj.appearance | ConvertTo-Json -Compress
# A locked clock passes the mouse through, so the right-click menu cannot be
# opened: unlock first, restore the original value when the run is done.
$cfgObj.locked = $false
[System.IO.File]::WriteAllText($config, ($cfgObj | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding($false)))
$env:TICKFLOW_SELFTEST = '1'
Start-Process -FilePath $exe | Out-Null

$h = [IntPtr]::Zero
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Milliseconds 250
  $h = Get-ClockWindow
  if ($h -ne [IntPtr]::Zero) {
    $rr = New-Object BandKit+RECT
    [BandKit]::GetWindowRect($h, [ref]$rr) | Out-Null
    # The tray/shadow helper window is only 16x16; the clock window only
    # becomes visible after show_window, so wait for a real sized window.
    if (($rr.Right - $rr.Left) -gt 200 -and ($rr.Bottom - $rr.Top) -gt 100) { break }
  }
}
if ($h -eq [IntPtr]::Zero) { Write-Output 'FAIL: clock window not found'; exit 2 }
$r = New-Object BandKit+RECT
[BandKit]::GetWindowRect($h, [ref]$r) | Out-Null
Write-Output ("clock window at ({0},{1}) {2}x{3}" -f $r.Left, $r.Top, ($r.Right - $r.Left), ($r.Bottom - $r.Top))

$summary = @{}
function Sample([string]$phase, [int]$seconds) {
  $n = 0; $hits = 0; $worst = $null
  $end = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $end) {
    $n++
    $p = Join-Path $Out ("$phase-{0:d3}.png" -f $n)
    # Non-client painting is intermittent. Reject the native caption even
    # between repaints, when the captured pixels might look correct.
    if (([BandKit]::GetWindowLongW($h, -16) -band 0x00CC0000) -ne 0) {
      Write-Output "FRAME [$phase] unexpected native frame or system menu"
      $hits++
    }
    # A missing caption style alone cannot guarantee a clean transparent top.
    $visible = New-Object BandKit+RECT
    $inset = [Math]::Round(48 * [BandKit]::GetDpiForWindow($h) / 96)
    if ([BandKit]::GetWindowRgnBox($h, [ref]$visible) -le 1 -or $visible.Top -lt $inset) {
      Write-Output "FRAME [$phase] native title area exposed"
      $hits++
    }
    if (-not [BandKit]::Shot($h, $p)) {
      Write-Output "CAPTURE [$phase] PrintWindow failed"
      $hits++
      continue
    }
    $b = Get-BandRows $p $MinRun
    if ($b.Count -gt 0) {
      $hits++
      $mx = ($b | Measure-Object -Property run -Maximum).Maximum
      Write-Output ("BAND [{0}] frame {1}: rows={2} longestRun={3}px y={4} x={5}..{6} rgb={7}" -f $phase, $n, $b.Count, $mx, $b[0].y, $b[0].x0, $b[0].x1, $b[0].rgb)
      if (-not $worst -or $mx -gt $worst.run) {
        $worst = [pscustomobject]@{ run = $mx; y = $b[0].y; rgb = $b[0].rgb; file = $p }
      }
    }
    Start-Sleep -Milliseconds $IntervalMs
  }
  $script:summary[$phase] = [pscustomobject]@{ frames = $n; hits = $hits; worst = $worst }
  Write-Output ("phase {0}: frames={1} bandFrames={2}" -f $phase, $n, $hits)
}

Sample 'startup' 2
Sample 'idle' $Seconds

Write-Output '--- open the settings window through the clock right-click menu ---'
$cfg = Get-Content $config -Raw | ConvertFrom-Json
[BandKit]::RightClick($cfg.position.x + 120, $cfg.position.y + 85)
Start-Sleep -Milliseconds 900
$menuShot = Join-Path $Out 'menu.png'
[BandKit]::Shot($h, $menuShot) | Out-Null
$panel = Find-MenuPanel $menuShot
if ($panel) {
  [BandKit]::LeftClick($r.Left + $panel.X0 + 42, $r.Top + $panel.Y0 + 26)
  Start-Sleep -Seconds 2
}
$settingsOpen = $false
foreach ($w in (Get-Process -Name TickFlow -ErrorAction SilentlyContinue | ForEach-Object { $_.MainWindowTitle })) {
  if ($w -and $w -ne 'TickFlow') { $settingsOpen = $true; Write-Output "  another window: $w" }
}
Write-Output "  settings window open: $settingsOpen"
Sample 'settings' $Seconds

Write-Output '--- move the clock window ---'
for ($i = 1; $i -le 5; $i++) {
  [BandKit]::SetWindowPos($h, [IntPtr]::Zero, $r.Left + 36 * $i, $r.Top + 22 * $i, 0, 0, 0x0001 -bor 0x0004) | Out-Null
  Start-Sleep -Milliseconds 600
}
Sample 'moved' $Seconds

$kept = $false
for ($i = 0; $i -lt 12; $i++) {
  $after = (Get-Content $config -Raw | ConvertFrom-Json).appearance | ConvertTo-Json -Compress
  if ($after -eq $before) { $kept = $true; break }
  Start-Sleep -Milliseconds 500
}
Write-Output ("appearance preserved by self-test: {0}" -f $kept)

# Cleanup: put the configuration back exactly as it was before this run.
Get-Process -Name TickFlow -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
[System.IO.File]::WriteAllText($config, $cfgRaw, (New-Object System.Text.UTF8Encoding($false)))
Start-Process -FilePath $exe | Out-Null
Start-Sleep -Seconds 3
Write-Output 'config restored, app relaunched'

Write-Output '--- summary ---'
$total = 0
foreach ($k in ($summary.Keys | Sort-Object)) {
  $s = $summary[$k]
  $total += $s.hits
  if ($s.worst) {
    Write-Output ("  {0}: frames={1} bandFrames={2} longestRun={3}px rgb={4}" -f $k, $s.frames, $s.hits, $s.worst.run, $s.worst.rgb)
  } else {
    Write-Output ("  {0}: frames={1} bandFrames={2} clean" -f $k, $s.frames, $s.hits)
  }
}
Write-Output "TOTAL band frames: $total"
if ($total -gt 0) { Write-Output 'FAIL: transparent window residue detected'; exit 1 }
Write-Output 'PASS: no residue band detected'
exit 0
