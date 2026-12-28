//! Halo's shared desktop and host engine. Only a bounded, UTF-8 JSON value crosses the ABI.
#[cfg(windows)]
mod capture;
mod client;
mod companion;
#[cfg(windows)]
mod desktop;
mod duplex;
mod receipt;
mod router;
mod weather;
use serde_json::{Value, json};

fn dispatch(v: &Value) -> Result<Value, &'static str> {
    match v["op"].as_str() {
        #[cfg(windows)]
        Some("capture" | "overlap") => capture::run(v),
        #[cfg(windows)]
        Some("cut") => Ok(capture::cut()),
        #[cfg(windows)]
        Some("desktop") => desktop::request(v),
        Some("route") => Ok(router::route(v)),
        Some("render") => client::render(v),
        Some("navigation") => Ok(client::navigation(v["demo"] == true)),
        Some("quote") => receipt::quote(v),
        Some("models") => Ok(receipt::models()),
        Some("barge") => duplex::evaluate(v),
        Some("habits") => companion::habits(v),
        Some("rhythm") => companion::rhythm(v),
        Some("learn") => companion::learn(v),
        Some("consider") => companion::consider(v),
        Some("validate") => companion::validate(v),
        Some("weather") => weather::report(v),
        Some("weather_intent") => Ok(weather::intent(v)),
        Some("version") => Ok(json!(1)),
        _ => Err("未知操作"),
    }
}

/// # Safety
/// Input must be readable for n bytes and output writable for capacity bytes.
/// The buffers belong to the caller. No reference lives beyond this function.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn halo_dispatch(
    input: *const u8,
    n: usize,
    out: *mut u8,
    capacity: usize,
) -> usize {
    if input.is_null() || out.is_null() || n > 131072 {
        return 0;
    }
    let Ok(buf) = std::panic::catch_unwind(|| {
        let bytes = unsafe { std::slice::from_raw_parts(input, n) };
        let result = serde_json::from_slice(bytes)
            .map_err(|_| "无效输入")
            .and_then(|v| dispatch(&v));
        let obj = match result {
            Ok(v) => json!({"result":v}),
            Err(msg) => json!({"error":msg}),
        };
        obj.to_string()
    }) else {
        return 0;
    };
    if buf.len() > capacity {
        return 0;
    }
    unsafe { std::ptr::copy_nonoverlapping(buf.as_ptr(), out, buf.len()) };
    buf.len()
}
