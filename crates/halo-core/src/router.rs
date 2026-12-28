//! Client routing policy. A selected cloud model never silently degrades to a local model.
use crate::weather;
use regex::Regex;
use serde_json::{Value, json};
use std::sync::LazyLock;
// Route private values locally. A topic such as password managers is ordinary conversation.
static SECRET: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)sk-[a-z0-9_-]{8,}|bearer\s+\S+|authorization\s*[:：]|[a-z]:\\|",
        r"(?:密码|验证码|口令|身份[证證](?:号)?|银行卡(?:号)?|密钥|password|passcode|api[ _-]?key)",
        r"\s*(?:[=:：＝]\s*\S|(?:是|为|改成|设为)\s*\S|[a-z0-9_!@#$%*.-]{4,})|",
        r"[0-9]{4,}\s*(?:是|为)?(?:我的)?(?:验证码|密码|口令)"
    )).unwrap()
});

pub fn route(v: &Value) -> Value {
    let text = v["text"].as_str().unwrap_or("").trim();
    if v["private"] == true || v["demo"] == true {
        return json!({"mode":if v["command"]==true{"task"}else{"model"}});
    }
    if v["cloud"] == true {
        if SECRET.is_match(text) {
            return json!({"mode":"protected"});
        }
        return json!({"mode":if v["available"]==true{"gpt"}else{"paused"}});
    }
    if v["direct"] == true {
        return json!({"mode":"direct"});
    }
    if v["command"] == true {
        return json!({"mode":"task"});
    }
    if !SECRET.is_match(text) {
        let plan = weather::intent(v);
        if !plan.is_null() {
            return json!({"mode":"weather","plan":plan});
        }
    }
    json!({"mode":"model"})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cloud_is_first_even_with_a_pending_local_question() {
        for q in [
            "提醒我今天把海报画完",
            "监督我",
            "记住上面的习惯",
            "我做完了",
            "明天天气如何",
            "停止播放",
            "密码管理器怎么用？",
            "什么是验证码？",
            "银行卡和信用卡有什么区别？",
        ] {
            let mut v = json!({"text":q,"direct":true,"command":true,"cloud":true,"available":true,"question":"obsolete"});
            assert_eq!(route(&v)["mode"], "gpt");
            v["available"] = json!(false);
            assert_eq!(route(&v)["mode"], "paused");
            v["private"] = json!(true);
            assert_eq!(route(&v)["mode"], "task");
        }
        assert_eq!(
            route(&json!({"text":"验证码1234","cloud":true,"available":true}))["mode"],
            "protected"
        );
    }
}
