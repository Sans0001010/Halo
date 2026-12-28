//! One explicit, foreground-only voice turn. No file, mixer or system volume access.
use serde_json::{Value, json};
use std::{
    ffi::c_void,
    sync::atomic::{AtomicU64, Ordering::SeqCst},
    time::{Duration, Instant},
};
static SERIAL: AtomicU64 = AtomicU64::new(0);
pub fn cut() -> Value {
    json!(SERIAL.fetch_add(1, SeqCst) + 1)
}
type Handle = *mut c_void;
#[repr(C)]
struct Format {
    kind: u16,
    channels: u16,
    rate: u32,
    bytes: u32,
    align: u16,
    bits: u16,
    extra: u16,
}
#[repr(C)]
#[derive(Default)]
struct Header {
    data: *mut i16,
    len: u32,
    recorded: u32,
    user: usize,
    flags: u32,
    loops: u32,
    next: Handle,
    reserved: usize,
}
#[link(name = "winmm")]
unsafe extern "system" {
    fn waveInOpen(
        device: *mut Handle,
        id: u32,
        fmt: *const Format,
        callback: usize,
        instance: usize,
        flags: u32,
    ) -> u32;
    fn waveInPrepareHeader(device: Handle, h: *mut Header, len: u32) -> u32;
    fn waveInAddBuffer(device: Handle, h: *mut Header, len: u32) -> u32;
    fn waveInStart(device: Handle) -> u32;
    fn waveInReset(device: Handle) -> u32;
    fn waveInUnprepareHeader(device: Handle, h: *mut Header, len: u32) -> u32;
    fn waveInClose(device: Handle) -> u32;
}
#[link(name = "user32")]
unsafe extern "system" {
    fn GetForegroundWindow() -> Handle;
    fn GetWindowThreadProcessId(hwnd: Handle, pid: *mut u32) -> u32;
}
const SIZE: u32 = size_of::<Header>() as u32;
const FAIL: &str = "无法使用默认麦克风，请检查设备和 Windows 麦克风权限。";
const END: &str = "通话已结束。";
struct Device {
    handle: Handle,
    frames: Vec<(Box<Header>, Box<[i16; 320]>)>,
}
impl Drop for Device {
    fn drop(&mut self) {
        // Buffers and descriptors remain pinned until WinMM gives ownership back.
        unsafe {
            waveInReset(self.handle);
            for (mut h, samples) in self.frames.drain(..) {
                if waveInUnprepareHeader(self.handle, &mut *h, SIZE) != 0 {
                    std::mem::forget((h, samples));
                }
            }
            waveInClose(self.handle);
        }
    }
}
#[derive(Default)]
struct Clip {
    blocks: usize,
    start: Option<usize>,
    loud: usize,
    silent: usize,
    voiced: usize,
    bytes: Vec<u8>,
}
impl Clip {
    fn feed(&mut self, frame: &[i16]) -> bool {
        let mean = frame.iter().map(|x| *x as f32).sum::<f32>() / 320.;
        let rms = (frame
            .iter()
            .map(|x| (*x as f32 - mean).powi(2))
            .sum::<f32>()
            / 320.)
            .sqrt();
        self.bytes
            .extend(frame.iter().flat_map(|x| x.to_le_bytes()));
        self.blocks += 1;
        if rms > 330. {
            self.loud += 1;
            self.voiced += 1
        } else {
            self.loud = 0
        }
        if self.start.is_none() && self.loud >= 3 {
            self.start = Some(self.blocks.saturating_sub(15) * 640);
        }
        if self.start.is_some() && rms < 200. {
            self.silent += 1
        } else {
            self.silent = 0
        }
        self.silent >= 38 || self.blocks >= 400
    }
    fn finish(mut self) -> Result<Vec<u8>, &'static str> {
        if let Some(start) = self.start
            && self.voiced >= 8
            && self.bytes.len() - start >= 6400
        {
            return Ok(self.bytes.split_off(start));
        }
        Err("没听清，已结束通话。")
    }
}
fn valid(v: &Value) -> bool {
    let mut pid = 0;
    let handle = unsafe { GetForegroundWindow() };
    unsafe { GetWindowThreadProcessId(handle, &mut pid) };
    pid == std::process::id()
        && v["hwnd"].as_u64() == Some(handle as u64)
        && v["serial"].as_u64() == Some(SERIAL.load(SeqCst))
}
fn record(v: &Value) -> Result<Vec<u8>, &'static str> {
    let format = Format {
        kind: 1,
        channels: 1,
        rate: 16000,
        bytes: 32000,
        align: 2,
        bits: 16,
        extra: 0,
    };
    let mut handle = std::ptr::null_mut();
    if !valid(v) {
        return Err(END);
    }
    if unsafe { waveInOpen(&mut handle, u32::MAX, &format, 0, 0, 0) } != 0 {
        return Err(FAIL);
    }
    let mut mic = Device {
        handle,
        frames: vec![],
    };
    // A completed 20ms block is consumed before being returned to the input driver.
    for _ in 0..12 {
        let mut pcm = Box::new([0i16; 320]);
        let mut h = Box::new(Header {
            data: pcm.as_mut_ptr(),
            len: 640,
            ..Default::default()
        });
        if unsafe { waveInPrepareHeader(handle, &mut *h, SIZE) } != 0 {
            return Err(FAIL);
        }
        mic.frames.push((h, pcm));
        if unsafe { waveInAddBuffer(handle, &mut *mic.frames.last_mut().unwrap().0, SIZE) } != 0 {
            return Err(FAIL);
        }
    }
    if !valid(v) || unsafe { waveInStart(handle) } != 0 {
        return Err(FAIL);
    }
    let mut clip = Clip::default();
    let started = Instant::now();
    while started.elapsed() < Duration::from_secs(8) {
        if !valid(v) {
            return Err(END);
        }
        let index = clip.blocks % mic.frames.len();
        let (h, samples) = &mut mic.frames[index];
        if unsafe { std::ptr::read_volatile(&raw const h.flags) } & 1 == 0 {
            std::thread::sleep(Duration::from_millis(8));
            continue;
        }
        if h.recorded != 640 {
            return Err(FAIL);
        }
        if clip.feed(&samples[..]) {
            break;
        }
        h.recorded = 0;
        if unsafe { waveInAddBuffer(handle, &mut **h, SIZE) } != 0 {
            return Err(FAIL);
        }
    }
    drop(mic);
    clip.finish()
}
pub fn run(v: &Value) -> Result<Value, &'static str> {
    if !valid(v) || !v["ticket"].is_string() {
        return Err(END);
    }
    let state = super::desktop::request(&json!({"area":"state"}))?;
    if state["epoch"] != v["epoch"]
        || state["speech"]["active"] != true
        || state["cloud"] != v["cloud"]
    {
        return Err(END);
    }
    let pcm = record(v)?;
    if !valid(v) {
        return Err(END);
    }
    super::desktop::submit(v, pcm)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn synthetic_gate() {
        let mut clip = Clip::default();
        for _ in 0..400 {
            clip.feed(&[110; 320]);
        }
        assert!(clip.finish().is_err());
        let mut clip = Clip::default();
        let samples: Vec<i16> = (0..320)
            .map(|i| if i % 2 == 0 { 900 } else { -900 })
            .collect();
        for _ in 0..11 {
            assert!(!clip.feed(&samples));
        }
        for i in 1..=38 {
            assert_eq!(clip.feed(&[0; 320]), i == 38);
        }
        assert_eq!(clip.finish().unwrap().len(), 49 * 640);
        assert!(run(&json!({"hwnd":0})).is_err());
    }
}
