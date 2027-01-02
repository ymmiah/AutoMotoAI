//! Fixed synthetic scope only; no webview or generic control surface.
use super::*;

fn lab_plan()->Value{json!({"actions":["read_file"],"roots":["project"],"windows":[],"duration":120,"max_actions":1})}
fn lab_action()->Value{json!({"kind":"read_file","root_id":"project","relative_path":"note.txt","window_id":null,"element_id":null})}
fn checked_hex(v:&Value,n:usize)->Result<String>{
    let s=v.as_str().ok_or("missing identifier")?;
    if s.len()!=n || !s.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b)){return Err("invalid identifier");}
    Ok(s.to_owned())
}
fn checked_result(v:Value)->Result<Value>{
    if v["ok"]!=true || !v["result"].is_object(){return Err("worker denied request");}
    Ok(v["result"].clone())
}
fn proposal_id(v:Value,k:&str)->Result<String>{checked_hex(&checked_result(v)?[k],32)}
fn review_fields(v:&Value,id:&str,session:Option<&str>,root:&Path)->Result<u64>{
    let o=v.as_object().ok_or("invalid review")?;
    let fields=["id","digest","plan","action","session","root_labels","readonly_enabled","hidden_window_fixture","git_fixture","input_fixture","remaining_ms"];
    if o.len()!=fields.len() || !fields.iter().all(|k|o.contains_key(*k)) ||
        checked_hex(&v["id"],32)?!=id || v["root_labels"]!=json!({"project":root}) ||
        v["readonly_enabled"]!=true || v["hidden_window_fixture"]!=false ||
        v["git_fixture"]!=false || v["input_fixture"]!=false {return Err("unexpected review scope");}
    checked_hex(&v["digest"],64)?;
    match session {
        None if v["session"].is_null() && v["action"].is_null() && v["plan"]==lab_plan()=>{},
        Some(s) if v["session"]==s && v["plan"].is_null() && v["action"]==lab_action()=>{},
        _=>return Err("unexpected review operation"),
    }
    let ms=v["remaining_ms"].as_u64().ok_or("invalid review deadline")?;
    if ms==0 || ms>120_000{return Err("review expired or invalid");}
    Ok(ms)
}
fn unchanged(before:&Value,after:&Value,elapsed:Duration,budget:Duration)->Result<()>{
    if elapsed>=budget || after["remaining_ms"].as_u64().unwrap_or(0)==0 ||
        after["remaining_ms"].as_u64()>before["remaining_ms"].as_u64(){return Err("review expired");}
    let mut a=before.clone();let mut b=after.clone();
    a.as_object_mut().ok_or("invalid review")?.remove("remaining_ms");
    b.as_object_mut().ok_or("invalid review")?.remove("remaining_ms");
    if a!=b{return Err("review changed");}
    Ok(())
}
fn exact_read(v:&Value)->Result<()>{
    if v["execution"]!="readonly" || v["result"]["data"]!="c3ludGhldGljIHRlc3Qgb25seQ==" ||
        v["result"]["sha256"]!=hex(digest::digest(&digest::SHA256,b"synthetic test only").as_ref()){
        return Err("unexpected synthetic file result");
    }
    Ok(())
}

#[cfg(all(windows,feature="native-consent-lab"))]
fn native_yes(description:String,budget:Duration)->bool{
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW,IDYES,MB_YESNOCANCEL,MB_DEFBUTTON2,MB_ICONQUESTION};
    let (send,receive)=mpsc::sync_channel(1);
    let deadline=Instant::now()+budget;
    // Native OS prompt, default No. No CLI, environment or browser approval.
    thread::spawn(move||{
        let caption:Vec<u16>="MewPilot | Isolated consent test".encode_utf16().chain(Some(0)).collect();
        let text:Vec<u16>=description.encode_utf16().chain(Some(0)).collect();
        let result=unsafe{MessageBoxW(0,text.as_ptr(),caption.as_ptr(),MB_YESNOCANCEL|MB_DEFBUTTON2|MB_ICONQUESTION)};
        let _=send.send(result==IDYES && Instant::now()<deadline);
    });
    // Timeout ends the worker and process, closing any still-open native dialog.
    matches!(receive.recv_timeout(budget),Ok(true)) && Instant::now()<deadline
}
#[cfg(all(windows,feature="native-consent-lab"))]
fn human_review(h:&mut Host,id:&str,session:Option<&str>,left:Duration)->Result<String>{
    let root=h.fixture.join("project");
    let before=checked_result(h.request("consent","review.details",json!({"review_id":id}))?)?;
    let ms=review_fields(&before,id,session,&root)?;
    let budget=Duration::from_millis(ms.min(60_000)).min(left);
    if budget<Duration::from_secs(1){return Err("review expired");}
    let start=Instant::now();
    let description=if session.is_none(){
        format!("1 of 2: Allow a limited test session?\n\nFolder: {}\nPermission: read only\nMaximum: one file read, 120 seconds\nNo other folders, apps, network or writes.\n\nDisposable lab only. No / Cancel stops.\nReview expires in {} seconds.",root.display(),budget.as_secs())
    }else{
        format!("2 of 2: Allow this exact file read?\n\nFile: {}\nOperation: read only (one time)\nNo other files, apps, network or writes.\n\nNo / Cancel stops. Review expires in {} seconds.",root.join("note.txt").display(),budget.as_secs())
    };
    let yes=native_yes(description,budget);
    let after=checked_result(h.request("consent","review.details",json!({"review_id":id}))?)?;
    review_fields(&after,id,session,&root)?;
    unchanged(&before,&after,start.elapsed(),budget)?;
    let digest=checked_hex(&before["digest"],64)?;
    if !yes{
        let r=checked_result(h.request("consent","review.reject",json!({"review_id":id,"digest":digest}))?)?;
        if r["declined"]!=true{return Err("decline not acknowledged");}
        return Err("declined by human");
    }
    proposal_id(h.request("consent","review.approve",json!({"review_id":id,"digest":digest}))?,"approved_id")
}
#[cfg(all(windows,feature="native-consent-lab"))]
pub(super) fn run()->Result<()>{
    if std::env::args().skip(1).collect::<Vec<_>>()!=["--synthetic-consent-lab"] ||
        std::env::var("MEWLITH_NATIVE_CONSENT_LAB").as_deref()!=Ok("1"){return Err("explicit isolated lab launch required");}
    let mut h=Host::start()?;
    let outcome=(||{
        let r=proposal_id(h.request("planner","session.propose",lab_plan())?,"review_id")?;
        let session=human_review(&mut h,&r,None,Duration::from_secs(120))?;
        let start=Instant::now();
        let r=proposal_id(h.request("planner","action.propose",json!({"session":session,"action":lab_action()}))?,"review_id")?;
        let approved=human_review(&mut h,&r,Some(&session),Duration::from_secs(120).saturating_sub(start.elapsed()))?;
        if approved!=r{return Err("approval binding changed");}
        let claim=checked_result(h.request("dispatch","action.claim",json!({"review_id":r}))?)?;
        if claim["action"]!=lab_action() || claim["execution"]!="disabled" || claim["remaining_ms"].as_u64().unwrap_or(0)==0{return Err("invalid lease");}
        let lease=checked_hex(&claim["lease_id"],32)?;
        exact_read(&checked_result(h.request("dispatch","lease.read",json!({"lease_id":lease}))?)?)
    })();
    let stopped=h.request("consent","stop",json!({})).and_then(checked_result);
    h.stop();
    if h.child.try_wait().ok().flatten().is_none(){return Err("worker not reaped");}
    if stopped?["stopped"]!=true{return Err("stop not acknowledged");}
    outcome?;
    println!("PASS: both native approvals, exact synthetic file bytes and SHA-256 verified; worker stopped.");
    Ok(())
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn real_typed_review_without_approval(){
        let mut h=Host::start().unwrap();let root=h.fixture.join("project");
        let id=proposal_id(h.request("planner","session.propose",lab_plan()).unwrap(),"review_id").unwrap();
        let v=checked_result(h.request("consent","review.details",json!({"review_id":id})).unwrap()).unwrap();
        assert!(review_fields(&v,&id,None,&root).is_ok());
        for (key,bad) in [("input_fixture",json!(true)),("root_labels",json!({"project":"different"})),("plan",json!({"actions":["git_status"]})),("remaining_ms",json!(0)),("digest",json!("invalid")),("session",json!("different")),("arbitrary",json!(true))]{
            let mut c=v.clone();c[key]=bad;assert!(review_fields(&c,&id,None,&root).is_err());
        }
        assert_eq!(h.request("dispatch","action.claim",json!({"review_id":id})).unwrap()["ok"],false);
        assert_eq!(h.request("consent","stop",json!({})).unwrap()["result"]["stopped"],true);
        h.stop();assert!(h.child.try_wait().unwrap().is_some());
    }
    #[test]
    fn refuses_changed_expired_and_extended_review(){
        let a=json!({"digest":"original","remaining_ms":1000});let mut b=json!({"digest":"original","remaining_ms":500});
        assert!(unchanged(&a,&b,Duration::from_millis(20),Duration::from_millis(500)).is_ok());
        assert!(unchanged(&a,&b,Duration::from_millis(500),Duration::from_millis(500)).is_err());
        b["digest"]=json!("changed");assert!(unchanged(&a,&b,Duration::ZERO,Duration::from_secs(1)).is_err());
        b["digest"]=json!("original");b["remaining_ms"]=json!(1001);assert!(unchanged(&a,&b,Duration::ZERO,Duration::from_secs(1)).is_err());
        b["remaining_ms"]=json!(0);assert!(unchanged(&a,&b,Duration::ZERO,Duration::from_secs(1)).is_err());
    }
    #[test]
    fn refuses_corrupt_result(){
        let v=json!({"execution":"readonly","result":{"data":"c3ludGhldGljIHRlc3Qgb25seQ==","sha256":hex(digest::digest(&digest::SHA256,b"synthetic test only").as_ref())}});
        assert!(exact_read(&v).is_ok());
        for key in ["data","sha256"]{let mut b=v.clone();b["result"][key]=json!("bad");assert!(exact_read(&b).is_err());}
    }
    #[test]
    fn requires_exact_action_and_session(){
        let root=Path::new("fixture/project");let id="a".repeat(32);let session="b".repeat(32);
        let v=json!({"id":id,"digest":"c".repeat(64),"plan":null,"action":lab_action(),"session":session,"root_labels":{"project":root},"readonly_enabled":true,"hidden_window_fixture":false,"git_fixture":false,"input_fixture":false,"remaining_ms":1000});
        assert!(review_fields(&v,&id,Some(&session),root).is_ok());
        assert!(review_fields(&v,&id,Some("different"),root).is_err());
        let mut b=v;b["action"]["relative_path"]=json!("real-user.txt");assert!(review_fields(&b,&id,Some(&session),root).is_err());
    }

    #[test]
    fn real_action_review_requires_independent_approval_and_rejects(){
        let mut h=Host::start().unwrap();
        let root=h.fixture.join("project");
        let sid=proposal_id(h.request("planner","session.propose",lab_plan()).unwrap(),"review_id").unwrap();
        // Explicit test-only mock session permission. No GUI approval claimed.
        let session=proposal_id(h.review(&sid,true),"approved_id").unwrap();
        let rid=proposal_id(h.request("planner","action.propose",json!({"session":session,"action":lab_action()})).unwrap(),"review_id").unwrap();
        let v=checked_result(h.request("consent","review.details",json!({"review_id":rid})).unwrap()).unwrap();
        assert!(review_fields(&v,&rid,Some(&session),&root).is_ok());
        assert_eq!(h.request("dispatch","action.claim",json!({"review_id":rid})).unwrap()["ok"],false);
        assert_eq!(h.request("consent","review.approve",json!({"review_id":rid,"digest":"0".repeat(64)})).unwrap()["ok"],false);
        assert_eq!(h.request("consent","review.reject",json!({"review_id":rid,"digest":v["digest"]})).unwrap()["result"]["declined"],true);
        assert_eq!(h.request("consent","review.approve",json!({"review_id":rid,"digest":v["digest"]})).unwrap()["ok"],false);
        assert_eq!(h.request("dispatch","action.claim",json!({"review_id":rid})).unwrap()["ok"],false);
        assert_eq!(h.request("consent","stop",json!({})).unwrap()["result"]["stopped"],true);
    }
}
