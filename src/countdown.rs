use std::time::{Duration, Instant};

/// 只在开始或继续时设置终点，不依赖窗口是否可见、帧率或系统时区。
#[derive(Default)]
pub enum Countdown {
    #[default]
    Idle,
    Running {
        duration: Duration,
        end: Instant,
    },
    Paused {
        duration: Duration,
        left: Duration,
    },
}

impl Countdown {
    pub fn toggle(&mut self, now: Instant, minutes: u32) {
        *self = match *self {
            Self::Running { duration, end } if end > now => Self::Paused {
                duration,
                left: end - now,
            },
            Self::Paused { duration, left } => Self::Running {
                duration,
                end: now + left,
            },
            _ => {
                let duration = Duration::from_secs(u64::from(minutes.clamp(1, 60)) * 60);
                Self::Running {
                    duration,
                    end: now + duration,
                }
            }
        };
    }

    /// 负值表示结束后经过的毫秒数，用于 00:00 的呼吸光。
    pub fn sample(&self, now: Instant) -> Option<(u64, i64, bool)> {
        let (duration, ms, paused) = match *self {
            Self::Idle => return None,
            Self::Running { duration, end } => {
                let ms = if end > now {
                    (end - now).as_millis().max(1) as i64
                } else {
                    -((now - end).as_millis() as i64)
                };
                (duration, ms, false)
            }
            Self::Paused { duration, left } => (duration, left.as_millis().max(1) as i64, true),
        };
        Some((duration.as_millis() as u64, ms, paused))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pause_and_resume_keep_the_original_duration() {
        let t = Instant::now();
        let mut c = Countdown::default();
        assert!(c.sample(t).is_none());
        c.toggle(t, 60);
        let later = t + Duration::from_millis(60_500);
        c.toggle(later, 5);
        let resume = later + Duration::from_secs(8000);
        assert_eq!(c.sample(resume), Some((3_600_000, 3_539_500, true)));
        c.toggle(resume, 1);
        assert_eq!(
            c.sample(resume + Duration::from_millis(500)),
            Some((3_600_000, 3_539_000, false))
        );
    }

    #[test]
    fn zero_does_not_loop_and_a_new_start_uses_the_latest_preset() {
        let t = Instant::now();
        let mut c = Countdown::default();
        c.toggle(t, 1);
        let end = t + Duration::from_secs(60);
        assert_eq!(c.sample(end), Some((60_000, 0, false)));
        assert_eq!(
            c.sample(end + Duration::from_secs(1)),
            Some((60_000, -1000, false))
        );
        c.toggle(end + Duration::from_secs(2), 25);
        assert_eq!(
            c.sample(end + Duration::from_secs(2)),
            Some((1_500_000, 1_500_000, false))
        );
    }
}
