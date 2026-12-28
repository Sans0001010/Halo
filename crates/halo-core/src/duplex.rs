//! Host-side echo rejection. Only blocks written to Halo's renderer enter the reference.
//! Match the delay on a coarse grid, refine it and subtract the correlated component.
use serde_json::{Value, json};
use std::sync::{LazyLock, Mutex};
use std::time::Instant;
#[derive(Default)]
struct Detector {
    reference: Vec<i16>,
    stamp: Option<Instant>,
    session: String,
    speech: u8,
    floor: f32,
}
static AUDIO: LazyLock<Mutex<Detector>> = LazyLock::new(|| Mutex::new(Detector::default()));
impl Detector {
    fn push(&mut self, data: &[u8], rate: usize) {
        if self.stamp.is_some_and(|s| s.elapsed().as_millis() > 600) {
            self.reference.clear()
        }
        self.stamp = Some(Instant::now());
        let read = |i: usize| i16::from_le_bytes([data[2 * i], data[2 * i + 1]]) as f32;
        for k in 0..(data.len() / 2 * 16000 / rate) {
            let n = k * rate / 16000;
            let f = (k * rate % 16000) as f32 / 16000.;
            let m = (n + 1).min(data.len() / 2 - 1);
            self.reference
                .push((read(n) * (1. - f) + read(m) * f) as i16);
        }
        let skip = self.reference.len().saturating_sub(9600);
        if skip > 0 {
            self.reference.drain(..skip);
        }
    }
    fn filter(&mut self, block: &mut [i16], playing: bool) -> bool {
        let avg = block.iter().map(|&v| v as f32).sum::<f32>() / block.len() as f32;
        let input: Vec<f32> = block.iter().map(|&v| v as f32 - avg).collect();
        let energy = input.iter().map(|s| s * s).sum::<f32>();
        let mut rms = (energy / 320.).sqrt();
        let has_ref = self.stamp.is_some_and(|s| s.elapsed().as_millis() < 600)
            && self.reference.len() >= 320;
        if has_ref && rms > 140. {
            let corr = |idx: usize, stride: usize| {
                let mut xy = 0.;
                let mut xx = 0.;
                let mut yy = 0.;
                for i in (0..320).step_by(stride) {
                    let x = self.reference[idx + i] as f32;
                    xy += x * input[i];
                    xx += x * x;
                    yy += input[i] * input[i];
                }
                (xy * xy / (xx * yy + 1.), xy / (xx + 1.))
            };
            let last = self.reference.len() - 320;
            let mut best = (0., 0);
            for i in (0..=last).step_by(2) {
                let score = corr(i, 5).0;
                if score > best.0 {
                    best = (score, i)
                }
            }
            let mut fit = (0., 0., 0);
            for i in best.1.saturating_sub(3)..=(best.1 + 3).min(last) {
                let (score, gain) = corr(i, 1);
                if score > fit.0 {
                    fit = (score, gain, i)
                }
            }
            if fit.0 > 0.68 {
                block.fill(0);
                return false;
            }
            if fit.0 > 0.1 {
                for (i, sample) in block.iter_mut().enumerate() {
                    *sample = (input[i] - fit.1 * self.reference[fit.2 + i] as f32) as i16;
                }
                rms *= (1. - fit.0).sqrt();
            }
        }
        if playing && !has_ref {
            block.fill(0);
            return false;
        }
        let threshold = if playing || has_ref {
            580.0_f32
        } else {
            330.0_f32
        }
        .max(self.floor * 2.8);
        if rms < threshold {
            self.floor = (0.96 * self.floor + 0.04 * rms).min(360.);
            block.fill(0);
            false
        } else {
            true
        }
    }
    fn process(&mut self, id: &str, samples: &mut [i16], playing: bool) -> bool {
        if self.session != id {
            self.session = id.into();
            self.speech = 0;
            self.floor = 70.;
        }
        let mut signal = false;
        for frame in samples.chunks_exact_mut(320) {
            if self.filter(frame, playing) {
                self.speech = self.speech.saturating_add(1)
            } else {
                self.speech = 0;
            }
            signal |= self.speech >= 5;
        }
        signal
    }
}
/// # Safety
/// The audio client supplies n initialized PCM bytes, not retained after return.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn halo_reference(p: *const u8, n: usize, rate: u32) {
    if p.is_null() || n < 2 || n > 65536 || n % 2 != 0 || !(8000..=96000).contains(&rate) {
        return;
    }
    if let Ok(mut state) = AUDIO.lock() {
        state.push(unsafe { std::slice::from_raw_parts(p, n) }, rate as usize);
    }
}
pub fn evaluate(v: &Value) -> Result<Value, &'static str> {
    let id = v["id"]
        .as_str()
        .filter(|s| !s.is_empty() && s.len() <= 96)
        .ok_or("无效会话")?;
    let mut pcm: Vec<i16> = serde_json::from_value(v["pcm"].clone()).map_err(|_| "无效帧")?;
    if pcm.len() != 960 {
        return Err("无效音频帧");
    }
    let onset =
        AUDIO
            .lock()
            .map_err(|_| "语音检测不可用")?
            .process(id, &mut pcm, v["playing"] == true);
    Ok(json!({"onset":onset,"pcm":pcm}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn echo_and_double_talk() {
        let mut d = Detector::default();
        let voice: Vec<i16> = (0..4800)
            .map(|i| ((i as f32 * 0.08).sin() * 1300. + (i as f32 * 0.021).sin() * 800.) as i16)
            .collect();
        d.push(
            &voice
                .iter()
                .flat_map(|x| x.to_le_bytes())
                .collect::<Vec<_>>(),
            16000,
        );
        for i in 0..3 {
            let mut a: Vec<_> = voice[(i * 960 + 25)..(i * 960 + 985)]
                .iter()
                .map(|x| *x / 2)
                .collect();
            assert!(!d.process("a", &mut a, true));
            assert!(a.iter().all(|x| *x == 0));
        }
        let mut first: Vec<i16> = (0..960)
            .map(|i| voice[i + 54] / 2 + ((i as f32 * 0.255).sin() * 2000.) as i16)
            .collect();
        assert!(!d.process("a", &mut first, true));
        assert!(d.process("a", &mut first, true));
        assert!(!d.process("new", &mut first, true));
    }
    #[test]
    fn no_reference_and_no_speech() {
        let mut d = Detector::default();
        for _ in 0..5 {
            assert!(!d.process("x", &mut [80; 960], false));
        }
        let mut a = [0i16; 960];
        for i in (0..960).step_by(2) {
            a[i] = 2000;
        }
        assert!(!d.process("x", &mut a, true));
        assert!(!d.process("x", &mut a, true));
    }
}
