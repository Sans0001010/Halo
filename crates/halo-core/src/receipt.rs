//! Checked host accounting. Round once, upwards, to micro-USD.
//! Text rates use thousandths of a microdollar. Voice rates use tenths.
use serde_json::{Value, json};
const INVALID: &str = "无效的费用回执";

// The selector, reservation and receipt share a model ID and one pricing table.
// Text rates are input / cached / output. Voice rates are audio in/out, text in/out.
const TEXT: &[(&str, &str, u64, [u64; 3])] = &[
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
    ("gpt-6.2-sol", "GPT-6.2 Sol", 180000, [2000, 100, 10000]),
    ("gpt-6.1-terra", "GPT-6.1 Terra", 90000, [1000, 50, 5000]),
    ("gpt-6-luna", "GPT-6 Luna", 30000, [100, 10, 500]),
    ("gpt-6.3-astra", "GPT-6.3 Astra", 720000, [8000, 400, 40000]),
    ("gpt-6.2-astra", "GPT-6.2 Astra", 720000, [8000, 400, 40000]),
    ("gpt-6.1-sol", "GPT-6.1 Sol", 180000, [2000, 100, 10000]),
    ("gpt-6-sol", "GPT-6 Sol", 180000, [2000, 200, 10000]),
    ("gpt-6-astra", "GPT-6 Astra", 900000, [10000, 1000, 50000]),
    ("gpt-5.6-sol", "GPT-5.6 Sol", 480000, [5000, 500, 30000]),
    ("gpt-5.6-terra", "GPT-5.6 Terra", 190000, [2000, 200, 12000]),
    ("gpt-5.6-luna", "GPT-5.6 Luna", 30000, [200, 20, 1200]),
    (
        "gpt-5.5-pro-2026-04-23",
        "GPT-5.5 Pro",
        2500000,
        [30000, 30000, 180000],
    ),
    (
        "gpt-5.4-pro-2026-03-05",
        "GPT-5.4 Pro",
        2500000,
        [30000, 30000, 180000],
    ),
    ("gpt-5.3-codex", "GPT-5.3 Codex", 160000, [1750, 175, 14000]),
    ("gpt-5.2-2025-12-11", "GPT-5.2", 120000, [1750, 175, 14000]),
    (
        "gpt-5.2-pro-2025-12-11",
        "GPT-5.2 Pro",
        1900000,
        [21000, 21000, 168000],
    ),
    ("gpt-5.1-2025-11-13", "GPT-5.1", 90000, [1250, 125, 10000]),
    ("gpt-4.1-2025-04-14", "GPT-4.1", 130000, [2000, 500, 8000]),
    (
        "gpt-4.1-mini-2025-04-14",
        "GPT-4.1 mini",
        30000,
        [400, 100, 1600],
    ),
    ("gpt-4o-2024-11-20", "GPT-4o", 160000, [2500, 1250, 10000]),
    (
        "gpt-4o-2024-08-06",
        "GPT-4o · 2024-08",
        160000,
        [2500, 1250, 10000],
    ),
    (
        "gpt-4o-mini-2024-07-18",
        "GPT-4o mini",
        30000,
        [150, 75, 600],
    ),
    ("chat-latest", "Chat Latest", 320000, [5000, 500, 30000]),
];
const VOICE: &[(&str, &str, u64, [u64; 4])] = &[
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
    ("gpt-realtime-2", "Realtime 2", 180000, [320, 640, 40, 240]),
    (
        "gpt-realtime-1.5",
        "Realtime 1.5",
        180000,
        [320, 640, 40, 160],
    ),
    (
        "gpt-realtime-2025-08-28",
        "Realtime",
        180000,
        [320, 640, 40, 160],
    ),
    (
        "gpt-realtime-mini-2025-12-15",
        "Realtime mini",
        50000,
        [100, 200, 6, 24],
    ),
];

fn base(id: &str) -> &str {
    if id.len() > 11 && id.is_ascii() && id.as_bytes()[id.len() - 11..].starts_with(b"-20") {
        &id[..id.len() - 11]
    } else {
        id
    }
}

fn healthcare(id: &str) -> bool {
    matches!(
        id,
        "gpt-6.3-astra"
            | "gpt-6.2-astra"
            | "gpt-6.2-sol"
            | "gpt-6.1-terra"
            | "gpt-6.1-sol"
            | "gpt-6-astra"
            | "gpt-6-luna"
    )
}

fn output_limit(id: &str) -> u64 {
    if id.starts_with("gpt-6")
        || id.starts_with("gpt-5.6")
        || id.contains("-pro-")
        || id == "gpt-5.3-codex"
    {
        4096
    } else {
        1200
    }
}

fn catalog<const N: usize>(choices: &[(&str, &str, u64, [u64; N])]) -> Vec<Value> {
    let mut list = vec![];
    for &(id, name, reserve, prices) in choices {
        let alias = base(id);
        let mut item = json!({"id":id,"name":name,"reserve":reserve,"family":alias,
            "output":output_limit(id),"input_rate":prices[0],"output_rate":prices[if N==3 {2} else {1}]});
        list.push(item.clone());
        if alias != id && !list.iter().any(|m| m["id"] == alias) {
            item["id"] = json!(alias);
            list.push(item);
        } else if healthcare(id) {
            item["id"] = json!(format!("{id}-healthcare"));
            item["family"] = item["id"].clone();
            item["name"] = json!(format!("{name} · 医疗"));
            list.push(item);
        }
    }
    list
}
pub fn models() -> Value {
    json!({"text":catalog(TEXT),"voice":catalog(VOICE)})
}

fn rates<const N: usize>(
    choices: &[(&'static str, &str, u64, [u64; N])],
    v: &Value,
) -> Result<(&'static str, u64, [u64; N]), &'static str> {
    let id = match v.get("model") {
        None => choices[0].0,
        Some(model) => model.as_str().ok_or(INVALID)?,
    };
    let id = match id.strip_suffix("-healthcare") {
        Some(root) if healthcare(root) => root,
        _ => id,
    };
    choices
        .iter()
        .find(|m| m.0 == id || base(m.0) == id)
        .map(|m| (m.0, m.2, m.3))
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
            let (id, limit, [price, cache, reply]) = rates(TEXT, v)?;
            let details = &u["input_tokens_details"];
            let cached = count(&details["cached_tokens"])?;
            let writes = details
                .get("cache_write_tokens")
                .map(count)
                .transpose()?
                .unwrap_or(0);
            let (short, long) = if let Some(ttl) = details
                .get("cache_write_tokens_details")
                .filter(|d| !d.is_null())
            {
                (
                    count(&ttl["ttl_30m_tokens"])?,
                    count(&ttl["ttl_12h_tokens"])?,
                )
            } else {
                (writes, 0)
            }; // Halo never requests extended retention.
            if cached + writes > input
                || short + long != writes
                || input > 272000
                || (writes > 0 && !id.starts_with("gpt-6") && !id.starts_with("gpt-5.6"))
                || !(1..=output_limit(id)).contains(&output)
            {
                return Err(INVALID);
            }
            // Input categories are disjoint. Keep quarter units until the final rounding.
            let ordinary = (input - cached - writes) * price + cached * cache + output * reply;
            (
                (ordinary * 4 + price * (short * 5 + long * 10)).div_ceil(4000),
                limit,
            )
        }
        Some("voice") => {
            let (_, limit, [audio_in, audio_out, text_in, text_out]) = rates(VOICE, v)?;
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
    fn sol_cache_writes_are_never_counted_twice() {
        let mut v = json!({"kind":"text","model":"gpt-6.2-sol","usage":{"input_tokens":12000,"input_tokens_details":{"cached_tokens":4000,"cache_write_tokens":7000,
            "cache_write_tokens_details":{"ttl_30m_tokens":3000,"ttl_12h_tokens":4000}},"output_tokens":1000,"total_tokens":13000}});
        assert_eq!(quote(&v), Ok(json!(39900)));
        v["usage"]["input_tokens_details"]["cache_write_tokens"] = json!(8000);
        assert!(quote(&v).is_err());
        for row in models()["text"].as_array().unwrap() {
            let id = &row["id"];
            let q = json!({"kind":"text","model":id,"usage":{"input_tokens":100,"input_tokens_details":{"cached_tokens":0},"output_tokens":1,"total_tokens":101}});
            assert!(quote(&q).is_ok(), "{id}");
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
