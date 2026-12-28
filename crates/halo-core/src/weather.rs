//! Explicit, on-demand Open-Meteo lookups. Never expose location in the IPC response.
use chrono::{Duration as Days, NaiveDateTime, Utc};
use regex::Regex;
use reqwest::blocking::Client;
use serde_json::{Value, json};
use std::{io::Read, sync::LazyLock, time::Duration};

type Result<T> = std::result::Result<T, &'static str>;
const NEED_CITY: &str = "你想查哪个城市？";
const NO_LOCATION: &str = "Windows 暂时无法定位。你想查哪个城市？";
const OFFLINE: &str = "暂时连不上天气服务，稍后再试试。";
const INCOMPLETE: &str = "天气数据不完整，请稍后再查。";
const EXPIRED: &str = "预报没有及时更新，稍后再查吧。";
const GEO: &str = "https://geocoding-api.open-meteo.com/v1/search";
const FORECAST: &str = "https://api.open-meteo.com/v1/forecast";

static CITY: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(?:[\p{Han}]{2,10}|[A-Za-z][A-Za-z -]{1,35})$").unwrap());
static PRIVATE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"我|你|他|家里|这里|附近|当前|本地|公司|学校|天气|街道|小区|地址|[路街巷号栋室村]|密码|账户|密钥|今天|明天|后天|怎么样|能不能|帮忙|请问|提醒|不想|怎么|还是|为什么|最近|下雨|(?i:password|secret|api key|token)").unwrap()
});
static SUBJECT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"天气|气温|下雨|有雨|降雨|会不会雨|要带伞|需要带伞|要不要带伞|带不带伞|下雪|冷不冷|热不热|多少度|温度|风大吗|出门穿什么|穿什么衣服").unwrap()
});
static LEAD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^(?:麻烦|可以|请问|请|能不能|你能|帮我|给我|查一下|查下|查询|查查|查|看看|看一下|告诉我|说说|想知道|我想知道|我在|我想看|我想查|在|一下|那里|那|Halo|[，, ])+").unwrap()
});
static DAY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"今天|今日|现在|明天|明日|后天|今晚|今早|明早|明晚|此刻").unwrap()
});
static FORWARD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^(?:那|那么)?(?:今天|现在|明天|后天|明早|今晚|明晚|今天晚上)(?:怎么样|呢|如何|会怎样)?$",
    )
    .unwrap()
});

fn city_ok(s: &str) -> bool {
    CITY.is_match(s) && !PRIVATE.is_match(s)
}

/// Untrusted text never goes directly to geocoding. Extract a single city or ask.
pub fn intent(v: &Value) -> Value {
    let text = v["text"]
        .as_str()
        .unwrap_or("")
        .trim()
        .trim_matches(['。', '！', '？', '!', '?', '，', ',', ' ']);
    let last = v["last"].as_str().unwrap_or("");
    let waiting = v["waiting"] == true;
    let follow = v["follow"] == true;
    if text.is_empty()
        || text.len() > 380
        || [
            "为什么",
            "讲解",
            "怎么查",
            "教我",
            "科普",
            "提醒我",
            "别查",
            "不要查",
            "接口",
            "写一",
            "翻译",
            "气温计",
            "空调",
            "CPU",
            "显卡",
            "烤箱",
            "水温",
            "发烧",
            "体温",
        ]
        .iter()
        .any(|x| text.contains(x))
    {
        return Value::Null;
    }
    let key = SUBJECT.find(text);
    let mut city = String::new();
    let mut index = if text.contains("后天") {
        2
    } else if text.contains("明天")
        || text.contains("明早")
        || text.contains("明晚")
        || text.contains("明日")
    {
        1
    } else {
        0
    };
    if let Some(m) = key {
        if [
            "下周",
            "周末",
            "大后天",
            "昨天",
            "前天",
            "后面几天",
            "未来一周",
            "一星期",
        ]
        .iter()
        .any(|x| text.contains(x))
        {
            return json!({"error":"我目前能查今天、明天和后天的预报。"});
        }
        let left = DAY.replace_all(&text[..m.start()], "");
        let left = LEAD.replace(&left, "");
        let place = left
            .trim_end_matches(['的', '，', ',', ' ', '会', '有', '吗', '呢'])
            .trim();
        if matches!(
            place,
            "" | "这里"
                | "这边"
                | "本地"
                | "当地"
                | "附近"
                | "我这"
                | "我这边"
                | "我这里"
                | "我所在城市"
                | "我所在地"
                | "当前位置"
                | "我所在的位置"
                | "这里现在"
                | "外面"
                | "出门"
                | "现在"
                | "会不会"
                | "会不"
                | "有没有"
                | "还"
                | "还会"
                | "需要"
                | "是否"
                | "要不要"
                | "出去"
                | "要"
                | "想问"
                | "出门要"
        ) {
            if place.is_empty() && follow && city_ok(last) {
                city = last.into()
            }
            if let Some(s) = text[m.end()..].strip_prefix(['，', ',', ' ']) {
                if city_ok(s)
                    && (s.chars().count() <= 4 || s.ends_with("市"))
                    && !s.contains("如何")
                {
                    city = s.to_owned()
                }
            }
        } else if city_ok(place) {
            city = place.to_owned()
        } else if place.contains("天气") || place.contains("怎么") || place.contains("多少") {
            return Value::Null;
        } else {
            return json!({"error":NEED_CITY,"waiting":true,"day":index});
        }
    } else if follow && FORWARD.is_match(text) {
        city = last.to_owned();
    } else if waiting || (follow && text.ends_with("市呢")) {
        let place = text.trim_start_matches("那").trim_end_matches('呢').trim();
        if [
            "取消",
            "不用了",
            "算了",
            "谢谢",
            "不用",
            "再见",
            "好的",
            "你好",
            "不查了",
        ]
        .contains(&place)
            || !city_ok(place)
            || (place.chars().count() > 4 && !place.ends_with('市'))
        {
            return Value::Null;
        }
        city = place.to_string();
        index = v["day"].as_i64().unwrap_or(0).clamp(0, 2);
    } else {
        return Value::Null;
    }
    if city.ends_with('市') && city.chars().count() > 2 {
        city.pop();
    }
    json!({"city":city,"day":index})
}

fn get(client: &Client, url: &'static str, params: &[(&str, String)]) -> Result<Value> {
    let res = client.get(url).query(params).send().map_err(|_| OFFLINE)?;
    if res.status().as_u16() != 200 {
        return Err(OFFLINE);
    }
    let mut buf = Vec::new();
    res.take(128001)
        .read_to_end(&mut buf)
        .map_err(|_| OFFLINE)?;
    if buf.len() > 128000 {
        return Err(INCOMPLETE);
    }
    serde_json::from_slice(&buf).map_err(|_| INCOMPLETE)
}

#[cfg(windows)]
fn locate() -> Result<(f64, f64)> {
    use windows::{
        Devices::Geolocation::Geolocator,
        Foundation::TimeSpan,
        Win32::System::WinRT::{RO_INIT_MULTITHREADED, RoInitialize, RoUninitialize},
    };
    // Always use an MTA thread. Do not call RequestAccessAsync, prompt for permissions,
    // change privacy settings, or fall back to IP geolocation on any failure.
    unsafe { RoInitialize(RO_INIT_MULTITHREADED) }.map_err(|_| NO_LOCATION)?;
    struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) {
            unsafe { RoUninitialize() }
        }
    }
    let _guard = Apartment;
    let geo = Geolocator::new().map_err(|_| NO_LOCATION)?;
    let op = geo
        .GetGeopositionAsyncWithAgeAndTimeout(
            TimeSpan {
                Duration: 3_000_000_000,
            },
            TimeSpan {
                Duration: 70_000_000,
            },
        )
        .map_err(|_| NO_LOCATION)?;
    let pos = op
        .join()
        .and_then(|p| p.Coordinate())
        .map_err(|_| NO_LOCATION)?;
    let accuracy = pos.Accuracy().map_err(|_| NO_LOCATION)?;
    let stamp =
        pos.Timestamp().map_err(|_| NO_LOCATION)?.UniversalTime / 10_000_000 - 11_644_473_600;
    if !(0.0..=50000.0).contains(&accuracy) || Utc::now().timestamp().abs_diff(stamp) > 600 {
        return Err(NO_LOCATION);
    }
    let point = pos
        .Point()
        .and_then(|p| p.Position())
        .map_err(|_| NO_LOCATION)?;
    Ok((
        (point.Latitude * 10.).round() / 10.,
        (point.Longitude * 10.).round() / 10.,
    ))
}
#[cfg(not(windows))]
fn locate() -> Result<(f64, f64)> {
    Err(NO_LOCATION)
}

fn num(v: &Value, min: f64, max: f64) -> Result<f64> {
    v.as_f64()
        .filter(|x| (min..=max).contains(x))
        .ok_or(INCOMPLETE)
}
fn sky(v: &Value) -> Result<&'static str> {
    Ok(match v.as_i64().ok_or(INCOMPLETE)? {
        0 => "晴",
        1 => "大致晴朗",
        2 => "多云",
        3 => "阴",
        45 => "雾",
        48 => "雾凇",
        51 | 53 | 55 => "毛毛雨",
        56 | 57 | 66 | 67 => "冻雨",
        61 | 63 | 65 => "雨",
        71 | 73 | 75 | 77 => "雪",
        80..=82 => "阵雨",
        85 | 86 => "阵雪",
        95 | 96 | 99 => "雷暴",
        _ => return Err(INCOMPLETE),
    })
}
fn render(d: &Value, title: &str, day: usize, utc: NaiveDateTime) -> Result<Value> {
    let offset = num(&d["utc_offset_seconds"], -43200., 50400.)?;
    let local = utc + Days::seconds(offset as i64);
    let cur = &d["current"];
    let daily = &d["daily"];
    let updated =
        NaiveDateTime::parse_from_str(cur["time"].as_str().ok_or(INCOMPLETE)?, "%Y-%m-%dT%H:%M")
            .map_err(|_| INCOMPLETE)?;
    let date = local.date() + Days::days(day as i64);
    if (local - updated).num_seconds().abs() > 5400 || daily["time"][day] != date.to_string() {
        return Err(EXPIRED);
    }
    let lo = num(&daily["temperature_2m_min"][day], -100., 100.)?;
    let hi = num(&daily["temperature_2m_max"][day], -100., 100.)?;
    let rain = num(&daily["precipitation_probability_max"][day], 0., 100.)?;
    if lo > hi {
        return Err(INCOMPLETE);
    }
    let sky_day = sky(&daily["weather_code"][day])?;
    let mut text = format!(
        "{title} · {} {}　{sky_day}，{lo}–{hi}°C，最高降水概率 {rain}%。",
        ["今天", "明天", "后天"][day],
        date.format("%m-%d")
    );
    if day == 0 {
        text += &format!(
            "\n现在{}，{}°C，体感 {}°C。",
            sky(&cur["weather_code"])?,
            num(&cur["temperature_2m"], -100., 100.)?,
            num(&cur["apparent_temperature"], -120., 120.)?
        );
    }
    let clock = updated.format("%H:%M").to_string();
    let (condition, temperature) = if day == 0 {
        (
            sky(&cur["weather_code"])?,
            format!("{:.0}°", num(&cur["temperature_2m"], -100., 100.)?),
        )
    } else {
        (sky_day, format!("{lo:.0}–{hi:.0}°"))
    };
    Ok(json!({
        "facts":format!("{text}\nOpen-Meteo · 当地时间 {clock} 更新"),
        "card":{
            "title": title, "when":format!("{}  {}",["今天","明天","后天"][day],date.format("%m/%d")),
            "condition":condition,"temperature":temperature,"updated":clock,
            "detail":if day==0 {
                format!("最高 {hi:.0}°   最低 {lo:.0}°    降水概率 {rain:.0}%")
            } else {format!("降水概率 {rain:.0}%")}
        }
    }))
}

pub fn report(v: &Value) -> Result<Value> {
    let day = v["day"].as_u64().filter(|i| *i <= 2).ok_or(NEED_CITY)? as usize;
    let city = v["city"].as_str().ok_or(NEED_CITY)?;
    let client = Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(7))
        .build()
        .map_err(|_| OFFLINE)?;
    let (lat, lon, title) = if city.is_empty() {
        if v["location"] != true {
            return Err(NEED_CITY);
        }
        let (lat, lon) = locate()?;
        (lat, lon, "你所在地区")
    } else {
        if !city_ok(city) {
            return Err(NEED_CITY);
        }
        let hits = get(
            &client,
            GEO,
            &[
                ("name", city.to_owned()),
                ("count", "5".into()),
                ("language", if city.is_ascii() { "en" } else { "zh" }.into()),
                ("format", "json".into()),
            ],
        )?;
        let hit = hits["results"]
            .as_array()
            .and_then(|a| {
                a.iter().find(|r| {
                    r["name"]
                        .as_str()
                        .is_some_and(|s| s.trim_end_matches('市').eq_ignore_ascii_case(city))
                })
            })
            .ok_or("没有找到这个城市。换个城市名试试？")?;
        (
            num(&hit["latitude"], -90., 90.)?,
            num(&hit["longitude"], -180., 180.)?,
            city,
        )
    };
    if !(-90.0..=90.0).contains(&lat) || !(-180.0..=180.0).contains(&lon) {
        return Err(NO_LOCATION);
    }
    let raw = get(
        &client,
        FORECAST,
        &[
            ("latitude", lat.to_string()),
            ("longitude", lon.to_string()),
            (
                "current",
                "temperature_2m,apparent_temperature,weather_code".into(),
            ),
            (
                "daily",
                "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
                    .into(),
            ),
            ("timezone", "auto".into()),
            ("forecast_days", "3".into()),
        ],
    )?;
    render(&raw, title, day, Utc::now().naive_utc())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn chinese_city_and_followup() {
        for (q, name, i) in [
            ("今天上海天气怎么样", "上海", 0),
            ("明天北京会下雨吗", "北京", 1),
            ("查一下广州的天气", "广州", 0),
            ("我这边天气呢", "", 0),
            ("后天天气", "", 2),
            ("今天天气怎么样？", "", 0),
        ] {
            assert_eq!(
                intent(&json!({"text":q})),
                json!({"city":name,"day":i}),
                "{q}"
            )
        }
        assert_eq!(
            intent(&json!({"text":"明天呢","last":"上海","follow":true})),
            json!({"city":"上海","day":1})
        );
        for q in [
            "为什么会下雨",
            "提醒我看天气",
            "我不想查",
            "今天吃什么",
            "CPU温度",
        ] {
            assert!(intent(&json!({"text":q})).is_null())
        }
        assert!(!city_ok("我家小区"));
        assert!(intent(&json!({"text":"工作安排呢","follow":true})).is_null());
        assert!(intent(&json!({"text":"换个话题聊聊","waiting":true})).is_null());
        assert!(report(&json!({"day":0,"city":"","location":false})).is_err());
    }
    #[test]
    fn handles_stale_and_bad_values() {
        let now = NaiveDateTime::parse_from_str("2027-01-02T08:00", "%Y-%m-%dT%H:%M").unwrap();
        let mut d = json!({"utc_offset_seconds":0,"current":{"time":"2027-01-02T07:45","temperature_2m":6,"apparent_temperature":3,"weather_code":1},
        "daily":{"time":["2027-01-02"],"temperature_2m_min":[-3],"temperature_2m_max":[7],"precipitation_probability_max":[25],"weather_code":[2]}});
        let result = render(&d, "上海", 0, now).unwrap();
        assert!(result["facts"].as_str().unwrap().contains("25%"));
        assert_eq!(result["card"]["temperature"], "6°");
        assert_eq!(result["card"]["updated"], "07:45");
        assert!(result.get("latitude").is_none());
        assert!(render(&d, "上海", 0, now + Days::days(1)).is_err());
        d["daily"]["weather_code"][0] = json!(200);
        assert!(render(&d, "上海", 0, now).is_err());
    }
}
