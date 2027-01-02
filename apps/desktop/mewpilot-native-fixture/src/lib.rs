//! Native Rust/Python interoperability fixture only.
//! No Tauri commands, browser capabilities, global input, real user files or shell.
#![cfg(any(test, all(windows,feature="native-consent-lab")))]
use ring::{digest, hmac};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::mpsc::{self, Receiver, Sender},
    thread,
    time::{Duration, Instant},
};

const MAX_FRAME: usize = 16_384;
const ROLES: [&str; 3] = ["planner", "consent", "dispatch"];
type Result<T> = std::result::Result<T, &'static str>;

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}
fn random<const N: usize>() -> [u8; N] {
    let mut data = [0; N];
    getrandom::getrandom(&mut data).expect("OS randomness");
    data
}
fn canonical(value: &Value) -> Result<Vec<u8>> {
    // The fixture accepts only printable ASCII strings and integer JSON. Refuse
    // other types instead of producing a different Python ensure_ascii encoding.
    fn check(v: &Value) -> bool {
        match v {
            Value::String(s) => s.bytes().all(|b| (32..=126).contains(&b)),
            Value::Number(n) => n.is_i64() || n.is_u64(),
            Value::Array(a) => a.iter().all(check),
            Value::Object(o) => o.iter().all(|(k,v)| k.bytes().all(|b| (32..=126).contains(&b)) && check(v)),
            _ => true,
        }
    }
    if !check(value) { return Err("unsupported fixture JSON"); }
    let raw=serde_json::to_vec(value).map_err(|_| "invalid JSON")?;
    if raw.len()>MAX_FRAME {return Err("oversized frame");}
    Ok(raw)
}
fn encode(value: &Value) -> Result<Vec<u8>> {
    let raw=canonical(value)?;
    let mut frame=(raw.len() as u32).to_be_bytes().to_vec();
    frame.extend(raw);
    Ok(frame)
}
fn read_frame(reader: &mut impl Read) -> Result<Value> {
    let mut header=[0;4];
    reader.read_exact(&mut header).map_err(|_| "missing frame")?;
    let size=u32::from_be_bytes(header) as usize;
    if size==0 || size>MAX_FRAME {return Err("invalid frame size");}
    let mut raw=vec![0;size];
    reader.read_exact(&mut raw).map_err(|_| "truncated frame")?;
    let value:Value=serde_json::from_slice(&raw).map_err(|_| "invalid JSON")?;
    // Canonical equality rejects duplicate fields, whitespace, reordered
    // fields, and unsupported representations before authentication.
    if !value.is_object() || canonical(&value)?!=raw {return Err("noncanonical frame");}
    Ok(value)
}
fn context(body:&Value,direction:&str)->Result<Vec<u8>> {
    let mut raw=format!("MewPilot-IPC-v1/{direction}\0").into_bytes();
    raw.extend(canonical(body)?);
    Ok(raw)
}
fn signed(key:&[u8;32],body:Value,direction:&str)->Result<Value> {
    let tag=hmac::sign(&hmac::Key::new(hmac::HMAC_SHA256,key),&context(&body,direction)?);
    let mut frame=body;
    frame["mac"]=Value::String(hex(tag.as_ref()));
    Ok(frame)
}
fn verify(key:&[u8;32],mut frame:Value,channel:&str,role:&str,seq:u64)->Result<Value> {
    let obj=frame.as_object_mut().ok_or("nonobject response")?;
    if obj.len()!=7 || !["version","channel","role","seq","ok","result","mac"].iter().all(|k|obj.contains_key(*k)) {
        return Err("unexpected response fields");
    }
    let mac=obj.remove("mac").ok_or("missing mac")?;
    let tag=mac.as_str().ok_or("invalid mac")?;
    if tag.len()!=64 || !tag.bytes().all(|b|b.is_ascii_hexdigit() && !b.is_ascii_uppercase()){return Err("invalid mac");}
    let mut decoded=[0;32];
    for (i,byte) in decoded.iter_mut().enumerate(){
        *byte=u8::from_str_radix(&tag[2*i..2*i+2],16).map_err(|_|"invalid mac")?;
    }
    hmac::verify(&hmac::Key::new(hmac::HMAC_SHA256,key),&context(&frame,"response")?,&decoded)
        .map_err(|_|"authentication failed")?;
    if frame["version"]!=1 || frame["channel"]!=channel || frame["role"]!=role ||
        frame["seq"].as_u64()!=Some(seq) || !frame["ok"].is_boolean() || !frame["result"].is_object(){
        return Err("response binding mismatch");
    }
    Ok(frame)
}

fn conventional_local_path(path: &Path) -> Result<PathBuf> {
    // Rust canonicalize on Windows returns a verbatim DOS path. The Python
    // worker compares a normalised opened Windows handle to a conventional
    // fixed-drive path; supply that exact spelling rather than broadening
    // the worker's identity checks. Never reinterpret UNC/device paths.
    #[cfg(windows)]
    {
        let text=path.to_str().ok_or("non-UTF8 fixture path")?;
        if let Some(rest)=text.strip_prefix(r"\\?\") {
            let b=rest.as_bytes();
            if b.len()>=3 && b[0].is_ascii_alphabetic() && b[1]==b':' && b[2]==b'\\' {
                return Ok(PathBuf::from(rest));
            }
            return Err("unsupported Windows path namespace");
        }
        let b=text.as_bytes();
        if b.len()<3 || !b[0].is_ascii_alphabetic() || b[1]!=b':' || b[2]!=b'\\' {
            return Err("nonlocal Windows fixture path");
        }
    }
    Ok(path.to_path_buf())
}
struct Host {
    child: Child,
    sender: Option<Sender<Vec<u8>>>,
    receiver: Receiver<Result<Value>>,
    worker: Option<thread::JoinHandle<()>>,
    keys: BTreeMap<&'static str,[u8;32]>,
    seq: BTreeMap<&'static str,u64>,
    channel: String,
    fixture: PathBuf,
}
impl Host {
    fn start() -> Result<Self> {
        let env_path=|name:&str|->Result<PathBuf>{
            let path=PathBuf::from(std::env::var_os(name).ok_or("fixture environment missing")?)
                .canonicalize().map_err(|_|"fixture path missing")?;
            conventional_local_path(&path)
        };
        let python=env_path("MEWPILOT_FIXTURE_PY")?;
        let source=env_path("MEWPILOT_FIXTURE_SOURCE")?;
        let guard=env_path("MEWPILOT_FIXTURE_GUARD")?;
        let root=env_path("MEWPILOT_FIXTURE_RUNROOT")?;
        if !source.join("mewlith/mewpilot_ipc.py").is_file() || !guard.join("sitecustomize.py").is_file(){return Err("invalid fixture source");}
        let fixture=root.join(hex(&random::<16>()));
        fs::create_dir(&fixture).map_err(|_|"fixture directory")?;
        let project=fixture.join("project");
        let audit=fixture.join("audit");
        let tmp=fixture.join("tmp");
        for dir in [&project,&audit,&tmp] {fs::create_dir(dir).map_err(|_|"fixture directory")?;}
        fs::write(project.join("note.txt"),b"synthetic test only").map_err(|_|"fixture file")?;
        let keys:BTreeMap<_,_>=ROLES.into_iter().map(|r|(r,random::<32>())).collect();
        let channel=hex(&random::<16>());
        let mut cmd=Command::new(&python);
        cmd.args(["-S","-B","-c","import sitecustomize; import runpy; runpy.run_module(\"mewlith.mewpilot_ipc\",run_name=\"__main__\")"]).current_dir(&fixture).env_clear();
        for name in ["SYSTEMROOT","WINDIR","LANG","LC_ALL","LD_LIBRARY_PATH"]{
            if let Some(value)=std::env::var_os(name){cmd.env(name,value);}
        }
        let pythonpath=std::env::join_paths([guard,source.clone()]).map_err(|_|"fixture python path")?;
        cmd.env("PYTHONPATH",pythonpath)
            .env("HOME",&fixture).env("USERPROFILE",&fixture)
            .env("TEMP",&tmp).env("TMP",&tmp)
            .env("FIXTURE_PORT","0").env("FIXTURE_NETWORK_LOG",fixture.join("blocked-network.log"))
            .env("MEWLITH_PILOT_EXPERIMENTAL","1").env("MEWLITH_PILOT_READONLY_EXPERIMENTAL","1")
            .env("MEWLITH_PILOT_TEST_GUARD","1")
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        #[cfg(windows)] {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        let mut child=cmd.spawn().map_err(|_|"worker start failed")?;
        let mut input=child.stdin.take().ok_or("missing stdin")?;
        let mut output=child.stdout.take().ok_or("missing stdout")?;
        let (sender,requests)=mpsc::channel::<Vec<u8>>();
        let (responses,receiver)=mpsc::channel();
        let worker=thread::spawn(move||{
            for frame in requests{
                let result=input.write_all(&frame).and_then(|_|input.flush()).map_err(|_|"pipe write")
                    .and_then(|_|read_frame(&mut output));
                let failed=result.is_err();
                if responses.send(result).is_err() || failed {break;}
            }
        });
        let mut host=Self{child,sender:Some(sender),receiver,worker:Some(worker),keys,seq:ROLES.into_iter().map(|r|(r,0)).collect(),channel,fixture};
        let key_values:BTreeMap<_,_>=host.keys.iter().map(|(k,v)|(*k,hex(v))).collect();
        // JSON uses the normal path text rather than a caller-supplied command.
        let bootstrap=json!({"version":1,"channel":host.channel,"keys":key_values,"roots":{"project":project},"windows":[],"audit_dir":audit});
        let hello=host.exchange(encode(&bootstrap)?,Duration::from_secs(5))?;
        let hello=verify(&host.keys["consent"],hello,&host.channel,"consent",0)?;
        if hello["ok"]!=true || hello["result"]!=json!({"state":"ready","execution":"readonly"}){return Err("unexpected hello");}
        Ok(host)
    }
    fn exchange(&mut self,raw:Vec<u8>,timeout:Duration)->Result<Value>{
        self.sender.as_ref().ok_or("worker stopped")?.send(raw).map_err(|_|"pipe closed")?;
        match self.receiver.recv_timeout(timeout) {
            Ok(Ok(value))=>Ok(value),
            _=>{self.stop();Err("worker stopped or timed out")}
        }
    }
    fn frame(&self,role:&'static str,seq:u64,op:&str,payload:Value)->Result<Value>{
        signed(self.keys.get(role).ok_or("unknown role")?,json!({"version":1,"channel":self.channel,"role":role,"seq":seq,"op":op,"payload":payload}),"request")
    }
    fn request(&mut self,role:&'static str,op:&str,payload:Value)->Result<Value>{
        let allowed=match role {
            "planner"=>matches!(op,"session.propose"|"action.propose"|"session.revoke"|"stop"),
            "consent"=>matches!(op,"review.details"|"review.approve"|"review.reject"|"status"|"session.revoke"|"stop"),
            "dispatch"=>matches!(op,"action.claim"|"lease.checkpoint"|"lease.read"|"stop"),
            _=>false,
        };
        if !allowed {return Err("operation unavailable to this fixture role");}
        let seq=self.seq[role]+1;
        if seq>4096 {self.stop();return Err("sequence budget exhausted");}
        let frame=self.frame(role,seq,op,payload)?;
        self.seq.insert(role,seq);
        let response=self.exchange(encode(&frame)?,Duration::from_secs(5))?;
        match verify(&self.keys[role],response,&self.channel,role,seq){
            Ok(body)=>Ok(body),
            Err(err)=>{self.stop();Err(err)}
        }
    }
    fn stop(&mut self) {
        self.sender.take();
        if self.child.try_wait().ok().flatten().is_none(){let _=self.child.kill();}
        let deadline=Instant::now()+Duration::from_secs(2);
        while self.child.try_wait().ok().flatten().is_none() && Instant::now()<deadline {thread::sleep(Duration::from_millis(10));}
        if self.child.try_wait().ok().flatten().is_some(){
            if let Some(worker)=self.worker.take(){let _=worker.join();}
        }
    }
    #[cfg(test)]
    fn review(&mut self,id:&str,accept:bool)->Value{
        let details=self.request("consent","review.details",json!({"review_id":id})).unwrap();
        assert_eq!(details["ok"],true);
        let digest=details["result"]["digest"].as_str().unwrap();
        // This is an explicit mock decision in the TEST, not real user consent.
        self.request("consent",if accept{"review.approve"}else{"review.reject"},json!({"review_id":id,"digest":digest})).unwrap()
    }
}
impl Drop for Host {fn drop(&mut self){self.stop();}}

mod lab;
#[cfg(all(windows,feature="native-consent-lab"))]
pub fn run_native_consent_lab()->std::result::Result<(), &'static str>{lab::run()}

#[cfg(test)]
mod tests {
use super::*;
fn plan()->Value{json!({"actions":["read_file"],"roots":["project"],"windows":[],"duration":30,"max_actions":2})}
fn action()->Value{json!({"kind":"read_file","root_id":"project","relative_path":"note.txt","window_id":null,"element_id":null})}
fn id(value:&Value,key:&str)->String{value["result"][key].as_str().unwrap().to_owned()}

#[test]
fn native_rust_host_reads_exact_approved_synthetic_file() {
    let mut h=Host::start().expect("real Python sidecar");
    let session_review=id(&h.request("planner","session.propose",plan()).unwrap(),"review_id");
    let session=id(&h.review(&session_review,true),"approved_id");
    let action_review=id(&h.request("planner","action.propose",json!({"session":session,"action":action()})).unwrap(),"review_id");
    assert_eq!(h.request("dispatch","action.claim",json!({"review_id":action_review})).unwrap()["ok"],false);
    assert_eq!(h.review(&action_review,true)["ok"],true);
    let lease=id(&h.request("dispatch","action.claim",json!({"review_id":action_review})).unwrap(),"lease_id");
    let output=h.request("dispatch","lease.read",json!({"lease_id":lease})).unwrap();
    assert_eq!(output["ok"],true);
    assert_eq!(output["result"]["execution"],"readonly");
    let result=&output["result"]["result"];
    assert_eq!(result["data"],"c3ludGhldGljIHRlc3Qgb25seQ==");
    assert_eq!(result["sha256"],hex(digest::digest(&digest::SHA256,b"synthetic test only").as_ref()));
    assert_eq!(h.request("dispatch","lease.read",json!({"lease_id":lease})).unwrap()["ok"],false);
    assert_eq!(h.request("consent","stop",json!({})).unwrap()["result"]["stopped"],true);
    h.stop();
    assert!(h.child.try_wait().unwrap().is_some());
    let mut logs=0;
    for entry in fs::read_dir(h.fixture.join("audit")).unwrap(){
        let path=entry.unwrap().path();
        if path.extension().and_then(|x|x.to_str())==Some("jsonl"){
            logs+=1;
            let log=fs::read_to_string(path).unwrap();
            assert!(log.contains("emergency_stop"));
            for key in h.keys.values(){assert!(!log.contains(&hex(key)));}
            assert!(!log.contains("synthetic test only"));
        }
    }
    assert_eq!(logs,1);
    let network=h.fixture.join("blocked-network.log");
    if network.is_file(){assert!(!fs::read_to_string(network).unwrap().lines().any(|line|line.starts_with("external")));}
    println!("RUST_NATIVE_PRIVATE_IPC_EXACT_READ_OK");
}
#[test]
fn declined_session_does_not_grant_authority(){
    let mut h=Host::start().unwrap();
    let review=id(&h.request("planner","session.propose",plan()).unwrap(),"review_id");
    assert_eq!(h.review(&review,false)["result"]["declined"],true);
    assert_eq!(h.request("planner","action.propose",json!({"session":review,"action":action()})).unwrap()["ok"],false);
}
#[test]
fn authenticated_replay_stops_real_sidecar(){
    let mut h=Host::start().unwrap();
    let frame=h.frame("planner",1,"session.propose",plan()).unwrap();
    assert!(h.exchange(encode(&frame).unwrap(),Duration::from_secs(5)).is_ok());
    assert!(h.exchange(encode(&frame).unwrap(),Duration::from_secs(5)).is_err());
    assert!(h.child.try_wait().unwrap().is_some());
}
#[test]
fn role_forgery_stops_real_sidecar(){
    let mut h=Host::start().unwrap();
    let frame=signed(&h.keys["planner"],json!({"version":1,"channel":h.channel,"role":"consent","seq":1,"op":"status","payload":{}}),"request").unwrap();
    assert!(h.exchange(encode(&frame).unwrap(),Duration::from_secs(5)).is_err());
    assert!(h.child.try_wait().unwrap().is_some());
}
#[test]
fn actual_pipe_timeout_reaps_worker(){
    let mut h=Host::start().unwrap();
    // Incomplete frame in the isolated test: worker waits for data, then
    // the native host deadline kills the exact direct Python process.
    let start=Instant::now();
    assert!(h.exchange(vec![0,0,0,20,b'{'],Duration::from_millis(250)).is_err());
    assert!(h.child.try_wait().unwrap().is_some());
    assert!(start.elapsed()<Duration::from_secs(3));
}
#[test]
fn invalid_frame_and_canonicalization_refused(){
    let raw=b"{\"a\":1,\"a\":2}";
    let mut buf=(raw.len() as u32).to_be_bytes().to_vec();buf.extend(raw);
    assert!(read_frame(&mut &buf[..]).is_err());
    assert!(read_frame(&mut &[0,0,64,1][..]).is_err());
    assert!(canonical(&json!({"text":"\u{00a3}"})).is_err());
}

#[cfg(windows)]
#[test]
fn conventional_windows_dos_paths_only(){
    assert_eq!(conventional_local_path(Path::new(r"\\?\C:\fixture\project")).unwrap(),PathBuf::from(r"C:\fixture\project"));
    assert!(conventional_local_path(Path::new(r"\\?\UNC\server\share")).is_err());
    assert!(conventional_local_path(Path::new(r"\\.\PhysicalDrive0")).is_err());
}
#[test]
fn local_host_role_allowlist_rejects_without_using_sequence(){
    let mut h=Host::start().unwrap();
    assert!(h.request("planner","review.approve",json!({})).is_err());
    assert_eq!(h.seq["planner"],0);
    assert!(h.request("planner","session.propose",plan()).unwrap()["ok"].as_bool().unwrap());
}
}
