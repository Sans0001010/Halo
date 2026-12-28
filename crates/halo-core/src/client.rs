//! Desktop view models. Never pass untrusted HTML to the desktop renderer.
use serde_json::{Value, json};
use std::fmt::Write;
fn escape(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}
fn inline(s: &str) -> String {
    let mut html = String::new();
    let mut rest = s;
    while !rest.is_empty() {
        let mut found = false;
        for (mark, start, end) in [
            ("**", "<b>", "</b>"),
            (
                "`",
                "<span style=\"font-family:Consolas;background-color:#f1f1f3\">",
                "</span>",
            ),
        ] {
            if let Some(after) = rest.strip_prefix(mark) {
                if let Some((block, tail)) = after.split_once(mark) {
                    html.push_str(start);
                    html.push_str(&escape(block));
                    html.push_str(end);
                    rest = tail;
                    found = true;
                    break;
                }
            }
        }
        if !found {
            let len = rest.chars().next().unwrap().len_utf8();
            html.push_str(&escape(&rest[..len]));
            rest = &rest[len..];
        }
    }
    html
}
pub fn render(value: &Value) -> Result<Value, &'static str> {
    let s = value["text"].as_str().ok_or("缺少文字")?;
    if s.len() > 65536 {
        return Err("内容过长");
    }
    if !s.contains("**")
        && !s.contains('`')
        && !s
            .lines()
            .any(|l| l.starts_with('#') || l.starts_with("- ") || l.starts_with("* "))
    {
        return Ok(json!({"rich":false,"text":s}));
    }
    let mut html = String::from("<div style=\"line-height:145%\">");
    let mut code = false;
    for (i, line) in s.lines().enumerate() {
        if i > 0 {
            html.push_str("<br>")
        }
        if line.starts_with("```") {
            code = !code;
            html.push_str(if code{"<span style=\"font-family:Consolas;white-space:pre-wrap;background-color:#f4f4f5\">"}else{"</span>"});
        } else if code {
            html.push_str(&escape(line));
        } else if let Some(title) = ["# ", "## ", "### ", "#### "]
            .iter()
            .find_map(|p| line.strip_prefix(p))
        {
            let _ = write!(
                html,
                "<span style=\"font-weight:600;font-size:17px\">{}</span>",
                inline(title)
            );
        } else if let Some(body) = line.strip_prefix("- ").or_else(|| line.strip_prefix("* ")) {
            let _ = write!(html, "•&nbsp; {}", inline(body));
        } else {
            html.push_str(&inline(line));
        }
    }
    if code {
        html.push_str("</span>")
    }
    html.push_str("</div>");
    Ok(json!({"rich":true,"text":html}))
}
pub fn navigation(demo: bool) -> Value {
    let mut keys = vec!["attention", "gpt", "listen", "controls", "life", "memory"];
    if demo {
        keys.extend(["home", "demo", "scenes", "platform"])
    }
    json!(keys)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rich_text_is_local_and_inert() {
        let text =
            render(&json!({"text":"### 概览\n- **今天** `<img src=file>`\n<script>"})).unwrap();
        let html = text["text"].as_str().unwrap();
        assert!(html.contains("<b>今天</b>"));
        assert!(!html.contains("<img") && !html.contains("<script"));
        assert!(html.contains("&lt;img"));
        assert_eq!(
            render(&json!({"text":"<a href=test>"})).unwrap()["rich"],
            false
        );
    }
    #[test]
    fn development_tools_are_separate() {
        assert_eq!(navigation(false).as_array().unwrap().len(), 6);
        assert!(
            navigation(true)
                .as_array()
                .unwrap()
                .contains(&json!("demo"))
        );
        assert!(
            !navigation(false)
                .as_array()
                .unwrap()
                .contains(&json!("demo"))
        );
    }
}
