//! Checked host accounting. Round once, upwards, to micro-USD.
//! Text rates use thousandths of a microdollar. Voice rates use tenths.
use serde_json::{Value, json};
const INVALID: &str = "无效的费用回执";

// The selector, reservation and receipt share a model ID and one pricing table.
// Text rates are input / cached / output. Voice rates are audio in/out, text in/out.
const TEXT: [(&str, &str, u64, [u64; 3]); 4] = [
    (
        "gpt-5.4-mini-2026-03-17",
        "GPT-5.4 mini",
        30_000,
        [750, 75, 4500],
    ),
    ("gpt-5.4-2026-03-05", "GPT-5.4", 160_000, [2500, 250, 15000]),
    ("gpt-5.5-2026-04-23", "GPT-5.5", 320_000, [5000, 500, 30000]),
    (
        "gpt-5.4-nano-2026-03-17",
        "GPT-5.4 nano",
        30_000,
        [200, 20, 1250],
    ),
];
const VOICE: [(&str, &str, u64, [u64; 4]); 2] = [
    (
        "gpt-realtime-2.1-mini",
        "Realtime 2.1 mini",
        50_000,
        [100, 200, 6, 24],
    ),
    (
        "gpt-realtime-2.1",
        "Realtime 2.1",
        180_000,
        [320, 640, 40, 240],
    ),
];

pub fn models() -> Value {
    let item =
        |id: &str, name: &str, reserve: u64| json!({"id":id, "name":name, "reserve":reserve});
    json!({
        "text": TEXT.iter().map(|m| item(m.0,m.1,m.2)).collect::<Vec<_>>(),
        "voice": VOICE.iter().map(|m| item(m.0,m.1,m.2)).collect::<Vec<_>>()
    })
}

fn rates<const N: usize>(
    choices: &[(&str, &str, u64, [u64; N])],
    v: &Value,
) -> Result<(u64, [u64; N]), &'static str> {
    let id = match v.get("model") {
        None => choices[0].0, // Previous host versions only use the original mini.
        Some(model) => model.as_str().ok_or(INVALID)?,
    };
    choices
        .iter()
        .find(|m| m.0 == id)
        .map(|m| (m.2, m.3))
        .ok_or(INVALID)
}

pub fn quote(v: &Value) -> Result<Value, &'static str> {
    let u = &v["usage"];
    let count = |value: &Value| value.as_u64().filter(|n| *n <= 1_000_000).ok_or(INVALID);
    let (input, output, total) = (
        count(&u["input_tokens"])?,
        count(&u["output_tokens"])?,
        count(&u["total_tokens"])?,
    );
    if input == 0 || input + output != total {
        return Err(INVALID);
    }
    let (amount, limit) = match v["kind"].as_str() {
        Some("text") => {
            let (limit, [price, cache, reply]) = rates(&TEXT, v)?;
            let cached = count(&u["input_tokens_details"]["cached_tokens"])?;
            if cached > input || !(1..=1200).contains(&output) {
                return Err(INVALID);
            }
            (
                ((input - cached) * price + cached * cache + output * reply).div_ceil(1000),
                limit,
            )
        }
        Some("voice") => {
            let (limit, [audio_in, audio_out, text_in, text_out]) = rates(&VOICE, v)?;
            let cancelled = v["interrupted"] == true;
            if total > 128000 || output > 512 {
                return Err(INVALID);
            }
            let mut tenths = 0;
            for (d, n, a, t, allow_empty) in [
                (&u["input_token_details"], input, audio_in, text_in, false),
                (
                    &u["output_token_details"],
                    output,
                    audio_out,
                    text_out,
                    cancelled,
                ),
            ] {
                let audio = count(&d["audio_tokens"])?;
                let text = count(&d["text_tokens"])?;
                if audio + text > n
                    || (audio == 0 && !allow_empty)
                    || d.get("image_tokens").is_some_and(|x| x.as_u64() != Some(0))
                {
                    return Err(INVALID);
                }
                // Residual and cached voice tokens use the conservative full rate.
                tenths += (n - text) * a + text * t;
            }
            (tenths.div_ceil(10), limit)
        }
        _ => return Err(INVALID),
    };
    if amount > limit {
        return Err(INVALID);
    }
    Ok(json!(amount))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn every_model_maps_to_its_own_tariff() {
        let mut v = json!({"kind":"text","usage":{"input_tokens":2000,"input_tokens_details":{"cached_tokens":1000},"output_tokens":1000,"total_tokens":3000}});
        for (m, amount) in TEXT.iter().zip([5325, 17750, 35500, 1470]) {
            v["model"] = json!(m.0);
            assert_eq!(quote(&v), Ok(json!(amount)));
        }
        for id in [VOICE[0].0, "", "invalid"] {
            v["model"] = json!(id);
            assert!(quote(&v).is_err());
        }
        let mut v = json!({"kind":"voice","usage":{"input_tokens":200,"output_tokens":200,"total_tokens":400,
            "input_token_details":{"audio_tokens":100,"text_tokens":100},
            "output_token_details":{"audio_tokens":100,"text_tokens":100}}});
        for (m, amount) in VOICE.iter().zip([3300, 12400]) {
            v["model"] = json!(m.0);
            assert_eq!(quote(&v), Ok(json!(amount)));
        }
    }
    #[test]
    fn text_rounding_and_bounds() {
        let mut v = json!({"kind":"text","usage":{"input_tokens":2,"input_tokens_details":{"cached_tokens":1},"output_tokens":1,"total_tokens":3}});
        assert_eq!(quote(&v), Ok(json!(6)));
        v["usage"]["input_tokens_details"]["cached_tokens"] = json!(3);
        assert!(quote(&v).is_err());
        v["usage"]["input_tokens"] = json!(u64::MAX);
        assert!(quote(&v).is_err());
    }
    #[test]
    fn voice_cancel_requires_input_and_valid_total() {
        let mut v = json!({"kind":"voice","usage":{"input_tokens":3,"output_tokens":0,"total_tokens":3,"input_token_details":{"audio_tokens":1,"text_tokens":2},"output_token_details":{"audio_tokens":0,"text_tokens":0}}});
        assert!(quote(&v).is_err());
        v["interrupted"] = json!(true);
        assert_eq!(quote(&v), Ok(json!(12)));
        v["usage"]["total_tokens"] = json!(0);
        assert!(quote(&v).is_err());
    }
}
