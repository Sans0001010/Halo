//! Checked host accounting. Round once, upwards, to micro-USD.
//! Text rates use thousandths of a microdollar. Voice rates use tenths.
use serde_json::{Value, json};
const INVALID: &str = "无效的费用回执";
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
            let cached = count(&u["input_tokens_details"]["cached_tokens"])?;
            if cached > input || !(1..=1200).contains(&output) {
                return Err(INVALID);
            }
            (
                ((input - cached) * 750 + cached * 75 + output * 4500).div_ceil(1000),
                30_000,
            )
        }
        Some("voice") => {
            let cancelled = v["interrupted"] == true;
            if total > 128000 || output > 512 {
                return Err(INVALID);
            }
            let mut tenths = 0;
            for (d, n, a, t, allow_empty) in [
                (&u["input_token_details"], input, 100, 6, false),
                (&u["output_token_details"], output, 200, 24, cancelled),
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
            (tenths.div_ceil(10), 50_000)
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
