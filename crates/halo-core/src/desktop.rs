//! WinUI adapter. The desktop token never crosses the UI ABI or the command line.
use reqwest::{blocking::Client, redirect::Policy};
use serde_json::{Value, json};
use std::{
    ffi::{CString, c_void},
    io::Read,
    path::PathBuf,
    ptr::null_mut,
    time::Duration,
};
type Handle = *mut c_void;
#[repr(C)]
struct Blob {
    len: u32,
    data: *mut u8,
}
#[link(name = "winsqlite3")]
unsafe extern "C" {
    fn sqlite3_open_v2(name: *const i8, db: *mut Handle, flags: i32, vfs: Handle) -> i32;
    fn sqlite3_close(db: Handle) -> i32;
    fn sqlite3_prepare_v2(db: Handle, sql: *const i8, n: i32, s: *mut Handle, tail: Handle) -> i32;
    fn sqlite3_step(s: Handle) -> i32;
    fn sqlite3_column_blob(s: Handle, i: i32) -> *mut u8;
    fn sqlite3_column_bytes(s: Handle, i: i32) -> i32;
    fn sqlite3_finalize(s: Handle) -> i32;
}
#[link(name = "crypt32")]
unsafe extern "system" {
    fn CryptUnprotectData(
        input: *const Blob,
        desc: Handle,
        entropy: Handle,
        reserved: Handle,
        prompt: Handle,
        flags: u32,
        out: *mut Blob,
    ) -> i32;
}
#[link(name = "kernel32")]
unsafe extern "system" {
    fn LocalFree(p: Handle) -> Handle;
}
struct Connection(Handle);
struct Statement(Handle);
impl Drop for Connection {
    fn drop(&mut self) {
        unsafe {
            sqlite3_close(self.0);
        }
    }
}
impl Drop for Statement {
    fn drop(&mut self) {
        unsafe {
            sqlite3_finalize(self.0);
        }
    }
}
fn demo() -> bool {
    std::env::args_os().any(|arg| arg == "--demo")
}
fn credential() -> Option<String> {
    let path = PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join(if demo() {
        r"Halo\demo\runtime.sqlite3"
    } else {
        r"Halo\local\runtime.sqlite3"
    });
    if !path.is_file() || path.is_symlink() {
        return None;
    }
    let file = CString::new(path.to_str()?).ok()?;
    let mut db = Connection(null_mut());
    let mut s = Statement(null_mut());
    // The statement owns the BLOB up to finalize. DPAPI gives a separate allocation.
    unsafe {
        if sqlite3_open_v2(file.as_ptr(), &mut db.0, 1, null_mut()) != 0
            || sqlite3_prepare_v2(
                db.0,
                c"SELECT value FROM prefs WHERE id=1".as_ptr(),
                -1,
                &mut s.0,
                null_mut(),
            ) != 0
            || sqlite3_step(s.0) != 100
        {
            return None;
        }
        let src = Blob {
            data: sqlite3_column_blob(s.0, 0),
            len: sqlite3_column_bytes(s.0, 0) as u32,
        };
        if src.data.is_null() || !(1..=4194304).contains(&src.len) {
            return None;
        }
        let mut out = Blob {
            len: 0,
            data: null_mut(),
        };
        if CryptUnprotectData(
            &src,
            null_mut(),
            null_mut(),
            null_mut(),
            null_mut(),
            1,
            &mut out,
        ) == 0
            || out.data.is_null()
        {
            return None;
        }
        let bytes = std::slice::from_raw_parts_mut(out.data, out.len as usize);
        let value = serde_json::from_slice::<Value>(bytes).ok();
        bytes.fill(0);
        LocalFree(out.data.cast());
        value?["desktop"]
            .as_str()
            .filter(|s| !s.is_empty())
            .map(str::to_owned)
    }
}
const DOWN: &str = "正在连接本机 Halo…";
const INVALID: &str = "操作没有完成，请检查主机状态。";
fn allowed(area: &str, action: &str) -> bool {
    matches!(
        (area, action),
        ("state", "")
            | (
                "gpt",
                "plan"
                    | "ask"
                    | "history"
                    | "archive_voice"
                    | "compact"
                    | "continuous"
                    | "select_model"
                    | "refresh_models"
                    | "cancel"
                    | "weather"
                    | "use_provider"
                    | "close"
                    | "save_key"
                    | "confirm"
            )
            | ("speech", "arm" | "answer" | "read" | "replies")
            | ("audio", "volume" | "limit" | "select" | "default")
            | ("voice", "preview" | "preset")
            | ("profiles", "open" | "closed" | "desk" | "night")
            | ("playback", "stop")
            | ("writer", "ask" | "cancel")
            | (
                "attention",
                "say"
                    | "stop_coaching"
                    | "edit_lead"
                    | "seen"
                    | "respond"
                    | "dismiss"
                    | "resolve"
                    | "set"
                    | "share"
                    | "preview"
                    | "forget"
            )
            | (
                "life",
                "chat"
                    | "task"
                    | "quiet"
                    | "add"
                    | "pause"
                    | "record"
                    | "research"
                    | "desk"
                    | "preview"
                    | "correct"
                    | "forget"
                    | "sample"
            )
            | ("pair", "start" | "approve" | "revoke")
            | (
                "attention",
                "lan_list" | "lan_enable" | "lan_disable" | "test_notice"
            )
            | ("senses", "privacy" | "guest")
    ) || (demo()
        && matches!(
            (area, action),
            ("events", "trigger")
                | ("morning", "replay")
                | (
                    "senses",
                    "signal"
                        | "scene"
                        | "home"
                        | "window"
                        | "channel"
                        | "zone"
                        | "light"
                        | "calibrate"
                        | "sample"
                        | "room"
                )
                | (
                    "platform",
                    "guard"
                        | "skill"
                        | "skill_back"
                        | "extension_install"
                        | "extension_test"
                        | "extension_uninstall"
                        | "extension_enable"
                        | "extension_disable"
                        | "extension_revoke"
                        | "extension_configure"
                        | "extension_rollback"
                        | "budget_setup"
                        | "budget_schedule"
                        | "budget_advance"
                        | "budget_reserve"
                        | "budget_settle"
                        | "release_check"
                        | "release_approve"
                        | "release_reject"
                        | "release_rollback"
                )
        ))
}
fn snapshot(d: &Value) -> Result<Value, &'static str> {
    if d["role"] != "desktop" || d["demo"] != demo() || !d["epoch"].is_string() {
        return Err(INVALID);
    }
    let g = &d["gpt"];
    let w = &d["writer"];
    let a = &d["attention"];
    let life = &d["life"];
    let locked = d["speech"]["privacy"] != false || d["speech"]["guest"] != false;
    if locked {
        return Ok(json!({"epoch":d["epoch"],"locked":true,"guest":d["speech"]["guest"]}));
    }
    let tasks: Vec<Value> = life["tasks"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|t| t["active"] == true)
        .take(60)
        .map(|t| json!({"id":t["id"],"version":t["version"],"title":t["title"],"due":t["due"],"supervised":t["supervised"],"coaching_end":t["coaching_end"]}))
        .collect();
    let memories: Vec<&Value> = a["memories"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|m| m["shared"] == true || m["share"] == true)
        .map(|m| &m["id"])
        .collect();
    let mut snapshot = json!({
        "epoch":d["epoch"], "result":d["result"], "locked":false,
        "cloud":g["enabled"], "continuous":g["continuous"], "ready":g["text_ready"],"reason":g["reason"],
        "models":g["models"], "text_model":g["text_model"], "voice_model":g["voice_model"],
        "budget":{"spent":g["spent"],"limit":g["limit"],"remaining":g["remaining"],"reserved":g["reserved"],"provider":g["provider"],"has_key":g["has_key"],"uncertain":g["uncertain"]},
        "audio":d["audio"], "device_id":d["device_id"], "devices":d["devices"], "presets":d["presets"],
        "voice_ready":g["voice_ready"], "job":g["job"], "speech":d["speech"],
        "situation":a["situation"],"attention_reason":a["reason"],"memories":a["memories"],"log":a["log"],
        "busy":g["busy"], "assessing":g["assessing"], "chat":g["chat"],
        "writer":{"answer":w["answer"],"error":w["error"],"available":w["available"],"busy":w["busy"],"generation":w["generation"],"interrupted":w["interrupted"]},
        "options":a["options"],"inbox":a["inbox"],"shared":memories,
        "device_labels":d["device_labels"],"rhythm":a["rhythm"],"nights":if demo(){d["demo_nights"].clone()}else{Value::Null},
        "library":{"records":life["records"],"modules":life["modules"],"virtual":life["virtual"]},
        "pair":d["pairing"],"demo":demo(),
        "sim":if demo(){json!({"morning":d["morning"],"senses":d["senses"],"platform":d["platform"]})}else{Value::Null},
        "bills":{"month":g["month"],"by_kind":g["by_kind"],"balance":g["balance"],"expires_in":g["expires_in"]},
        "tasks":tasks,"target":life["target"],"quiet":life["day_quiet"]
    });
    snapshot["leads"] = a["leads"].clone();
    snapshot["conversation"] = life["conversation_id"].clone();
    snapshot["history_issue"] = g["history_issue"].clone();
    Ok(snapshot)
}
pub fn request(v: &Value) -> Result<Value, &'static str> {
    let area = v["area"].as_str().ok_or(INVALID)?;
    let action = v["action"].as_str().unwrap_or("");
    if !allowed(area, action) {
        return Err(INVALID);
    }
    let token = credential().ok_or(DOWN)?;
    let base = if demo() {
        "http://127.0.0.1:8866"
    } else {
        "http://127.0.0.1:8865"
    };
    let client = Client::builder()
        .redirect(Policy::none())
        .no_proxy()
        .timeout(Duration::from_secs(6))
        .build()
        .map_err(|_| DOWN)?;
    let req = if area == "state" {
        client.get(format!("{base}/v1/state"))
    } else {
        let id = v["id"]
            .as_str()
            .filter(|id| id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()))
            .ok_or(INVALID)?;
        let epoch = v["epoch"].as_str().ok_or(INVALID)?;
        let send = match area {
            "events" => client.post(format!("{base}/v1/events")).json(&v["data"]),
            "audio" | "voice" | "playback" | "pair" | "morning" => client
                .post(format!("{base}/v1/{area}/{action}"))
                .json(&v["data"]),
            "profiles" => client
                .put(format!("{base}/v1/audio/profiles/{action}"))
                .json(&json!({})),
            _ => client
                .post(format!("{base}/v1/work/{area}"))
                .json(&json!({"action":action,"data":v["data"]})),
        };
        send.header("X-Request-ID", id)
            .header("X-Control-Epoch", epoch)
    };
    response(req, area, token, base)
}
pub struct Monitor {
    client: Client,
    token: String,
    job: String,
    epoch: String,
}
impl Monitor {
    pub fn new(v: &Value) -> Result<Self, &'static str> {
        let client = Client::builder()
            .redirect(Policy::none())
            .no_proxy()
            .timeout(Duration::from_millis(650))
            .build()
            .map_err(|_| DOWN)?;
        Ok(Self {
            client,
            token: credential().ok_or(DOWN)?,
            job: v["job"].as_str().ok_or(INVALID)?.into(),
            epoch: v["epoch"].as_str().ok_or(INVALID)?.into(),
        })
    }
    pub fn filter(&self, pcm: &[i16]) -> Result<(Vec<i16>, bool), &'static str> {
        let base = "http://127.0.0.1:8865";
        let payload: Vec<u8> = pcm.iter().flat_map(|s| s.to_le_bytes()).collect();
        let res = self
            .client
            .post(format!("{base}/v1/speech/overlap"))
            .bearer_auth(&self.token)
            .header("Origin", base)
            .header("X-Control-Epoch", &self.epoch)
            .header("X-Voice-Job", &self.job)
            .header("Content-Type", "application/octet-stream")
            .body(payload)
            .send()
            .and_then(|r| r.error_for_status())
            .map_err(|_| "插话检测已停止。")?;
        let answer: Value = serde_json::from_reader(res.take(16384)).map_err(|_| INVALID)?;
        let samples: Vec<i16> =
            serde_json::from_value(answer["pcm"].clone()).map_err(|_| INVALID)?;
        if samples.len() != 960 {
            return Err(INVALID);
        }
        Ok((samples, answer["busy"] == true))
    }
}
pub fn submit(v: &Value, pcm: Vec<u8>) -> Result<Value, &'static str> {
    let token = credential().ok_or(DOWN)?;
    let base = if demo() {
        "http://127.0.0.1:8866"
    } else {
        "http://127.0.0.1:8865"
    };
    let client = Client::builder()
        .redirect(Policy::none())
        .no_proxy()
        .timeout(Duration::from_secs(16))
        .build()
        .map_err(|_| DOWN)?;
    let kind = if v["cloud"] == true {
        "realtime"
    } else {
        "pcm"
    };
    let req = client
        .post(format!("{base}/v1/speech/{kind}"))
        .header("X-Control-Epoch", v["epoch"].as_str().ok_or(INVALID)?)
        .header("X-Voice-Ticket", v["ticket"].as_str().ok_or(INVALID)?)
        .header("Content-Type", "application/octet-stream")
        .body(pcm);
    response(req, kind, token, base)
}
fn response(
    req: reqwest::blocking::RequestBuilder,
    area: &str,
    token: String,
    base: &str,
) -> Result<Value, &'static str> {
    let res = req
        .bearer_auth(token)
        .header("Origin", base)
        .header("Cache-Control", "no-store")
        .send()
        .map_err(|_| {
            if area == "state" {
                DOWN
            } else {
                "没有收到回执，请核对后再试。"
            }
        })?;
    let ok = res.status().is_success();
    let mut body = Vec::new();
    res.take(4_194_304)
        .read_to_end(&mut body)
        .map_err(|_| DOWN)?;
    let d: Value = serde_json::from_slice(&body).map_err(|_| INVALID)?;
    if !ok {
        return Ok(json!({"issue":d["error"].as_str().unwrap_or(INVALID)}));
    }
    if area == "pcm" {
        return Ok(json!({"transcript":d["text"]}));
    }
    snapshot(&d)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_client_scope() {
        assert!(!allowed("../speech", "arm"));
        assert!(!allowed("profiles", "delete"));
        assert!(!allowed("senses", "capture"));
        let mut d =
            json!({"role":"desktop","demo":false,"epoch":"epoch","gpt":{"chat":{"text":"SECRET"}}});
        assert!(!snapshot(&d).unwrap().to_string().contains("SECRET"));
        d["role"] = json!("phone");
        assert!(snapshot(&d).is_err());
    }
}
