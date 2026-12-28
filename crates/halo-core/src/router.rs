//! Client routing policy. A selected cloud model never silently degrades to a local model.
use crate::weather;
use regex::Regex;
use serde_json::{Value, json};
use std::sync::LazyLock;
static EXPLANATION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^(?:你知道|请问|我想知道|帮我解释|请解释|解释一下|怎么|如何|为什么|什么是|有哪些|能否解释|可以解释|教我|帮我写|帮我起草|请帮我起草|分析一下|我想了解)|是什么意思[？?]?$").unwrap()
});
static SECRET: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)sk-[a-z0-9_-]{8,}|密码|验证码|口令|身份[证證]|银行卡|密钥|bearer\s|authorization\s*:|[a-z]:\\").unwrap()
});

pub fn route(v: &Value) -> Value {
    let text = v["text"].as_str().unwrap_or("").trim();
    if v["private"] == true || v["demo"] == true {
        return json!({"mode":if v["command"]==true{"task"}else{"model"}});
    }
    if v["direct"] == true {
        return json!({"mode":"direct"});
    }
    if v["command"] == true
        && !(v["cloud"] == true && EXPLANATION.is_match(text) && !SECRET.is_match(text))
    {
        return json!({"mode":"task"});
    }
    if !SECRET.is_match(text) {
        let plan = weather::intent(v);
        if !plan.is_null() {
            return json!({"mode":"weather","plan":plan});
        }
    }
    if v["cloud"] == true {
        if SECRET.is_match(text) {
            return json!({"mode":"protected"});
        }
        return json!({"mode":if v["available"]==true{"gpt"}else{"paused"}});
    }
    json!({"mode":"model"})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn does_not_substitute_canned_or_local_answers() {
        let mut v =
            json!({"text":"你知道怎么发送邮件吗","command":true,"cloud":true,"available":true});
        assert_eq!(route(&v)["mode"], "gpt");
        v["text"] = json!("帮我发送邮件");
        assert_eq!(route(&v)["mode"], "task");
        v["text"] = json!("聊聊");
        v["command"] = json!(false);
        v["available"] = json!(false);
        assert_eq!(route(&v)["mode"], "paused");
        v["text"] = json!("明天天气如何");
        assert_eq!(route(&v)["mode"], "weather");
        v["private"] = json!(true);
        assert_eq!(route(&v)["mode"], "model");
    }
}
