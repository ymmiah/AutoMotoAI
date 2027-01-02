//! Actual native developer test entry point in the Mewlith binary, not a webview.
//! The only action is the existing two-prompt synthetic read. No application
//! startup, plugins, IPC commands, arbitrary paths, desktop input or Git writes.
use std::{
    fs, io::{Read, Write}, path::{Path, PathBuf}, process::{Child, Command, Stdio},
    os::windows::{fs::MetadataExt, io::{AsRawHandle, FromRawHandle, OwnedHandle}, process::CommandExt},
    sync::{Arc, Mutex}, thread, time::{Duration, Instant},
};
use sha2::{Digest, Sha256};
use tauri::{Manager, RunEvent};
use tauri::menu::{Menu, MenuItem, Submenu};
use windows_sys::Win32::System::{
    JobObjects::{AssignProcessToJobObject, CreateJobObjectW, IsProcessInJob, QueryInformationJobObject,
        SetInformationJobObject, TerminateJobObject, JobObjectBasicAccountingInformation,
        JobObjectExtendedLimitInformation, JOBOBJECT_BASIC_ACCOUNTING_INFORMATION,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE},
    Threading::GetCurrentProcess,
};
const LABEL: &str = "mewpilot-isolated-native";
const START: &str = "mewpilot-native-lab-start";
const STOP: &str = "mewpilot-native-lab-stop";
const CLOSE: &str = "mewpilot-native-lab-close";
const LIMIT: Duration = Duration::from_secs(145);
type Result<T> = std::result::Result<T, &'static str>;

fn hex(b: &[u8]) -> String { b.iter().map(|x| format!("{x:02x}")).collect() }
fn token() -> Result<[u8;32]> {
    let mut b = [0;32]; getrandom::getrandom(&mut b).map_err(|_| "OS randomness unavailable")?; Ok(b)
}
fn digest(bytes: &[u8]) -> String { hex(&Sha256::digest(bytes)) }
fn valid_ticket(tok: &[u8], want: &str) -> bool { tok.len() == 32 && want.len() == 64 && digest(tok) == want }

fn fixed_path(s: &str, dir: bool) -> Result<PathBuf> {
    let p = PathBuf::from(s); let b = s.as_bytes();
    if b.len() < 3 || !b[0].is_ascii_alphabetic() || b[1] != b':' || b[2] != b'\\' || !p.is_absolute() {
        return Err("fixed local path required");
    }
    let drive: Vec<u16> = s[..3].encode_utf16().chain(Some(0)).collect();
    if unsafe { windows_sys::Win32::Storage::FileSystem::GetDriveTypeW(drive.as_ptr()) } != 3 {
        return Err("non-fixed local drive");
    }
    for a in p.ancestors().filter(|a| !a.as_os_str().is_empty()) {
        let m = fs::symlink_metadata(a).map_err(|_| "lab path unavailable")?;
        if m.file_attributes() & 0x400 != 0 || m.file_type().is_symlink() { return Err("reparse point refused"); }
    }
    let m = fs::metadata(&p).map_err(|_| "lab path unavailable")?;
    if (dir && !m.is_dir()) || (!dir && !m.is_file()) { return Err("unexpected lab path type"); }
    let canonical = p.canonicalize().map_err(|_| "lab path unavailable")?;
    let actual = canonical.to_str().ok_or("invalid local path")?
        .strip_prefix(r"\\?\").ok_or("invalid fixed path namespace")?;
    if !actual.eq_ignore_ascii_case(s) { return Err("lab path changed"); }
    Ok(p)
}

struct Config { root: PathBuf, python: PathBuf }
impl Config {
    fn load() -> Result<Self> {
        // Explicit build-time paths and digest, never supplied by a model/IPC or runtime env.
        let root = fixed_path(option_env!("MEWPILOT_SHELL_LAB_ROOT").ok_or("lab build path absent")?, true)?;
        let python = fixed_path(option_env!("MEWPILOT_SHELL_LAB_PY").ok_or("lab interpreter absent")?, false)?;
        if fs::metadata(&python).map_err(|_| "interpreter unavailable")?.len() > 32*1024*1024 {
            return Err("interpreter too large");
        }
        let bytes = fs::read(&python).map_err(|_| "interpreter unavailable")?;
        if bytes.len() > 32*1024*1024 ||
            digest(&bytes) != option_env!("MEWPILOT_SHELL_LAB_PY_SHA").ok_or("interpreter digest absent")? {
            return Err("interpreter checksum mismatch");
        }
        Ok(Self { root, python })
    }
}
fn new_dir(parent: &Path, prefix: &str) -> Result<PathBuf> {
    let p = parent.join(format!("{prefix}-{}", hex(&token()?)));
    fs::create_dir(&p).map_err(|_| "cannot create isolated directory")?; Ok(p)
}
fn write_new(path: &Path, bytes: &[u8]) -> Result<()> {
    fs::OpenOptions::new().write(true).create_new(true).open(path)
        .and_then(|mut f| f.write_all(bytes)).map_err(|_| "cannot write isolated fixture")
}
fn fixture(cfg: &Config) -> Result<(PathBuf,PathBuf,PathBuf)> {
    let root = new_dir(&cfg.root, "worker")?;
    let source = root.join("source"); let guard = root.join("guard"); let runs = root.join("runs");
    for p in [&source,&guard,&runs] { fs::create_dir(p).map_err(|_| "fixture directory unavailable")?; }
    let pkg = source.join("mewlith"); fs::create_dir(&pkg).map_err(|_| "fixture package unavailable")?;
    for (name,bytes) in [
        ("__init__.py",include_bytes!("../../../../mewlith/__init__.py").as_slice()),
        ("mewpilot_broker.py",include_bytes!("../../../../mewlith/mewpilot_broker.py").as_slice()),
        ("mewpilot_ipc.py",include_bytes!("../../../../mewlith/mewpilot_ipc.py").as_slice()),
        ("mewpilot_readonly.py",include_bytes!("../../../../mewlith/mewpilot_readonly.py").as_slice()),
        ("native_handles.py",include_bytes!("../../../../mewlith/native_handles.py").as_slice()),
    ] { write_new(&pkg.join(name),bytes)?; }
    write_new(&guard.join("sitecustomize.py"),include_bytes!("../../../../scripts/artifact_ui_fixture/guard/sitecustomize.py"))?;
    Ok((source,guard,runs))
}
fn worker_ticket() -> Result<()> {
    let mut in_job = 0;
    if unsafe { IsProcessInJob(GetCurrentProcess(),std::ptr::null_mut(),&mut in_job) } == 0 || in_job == 0 {
        return Err("worker must be in a containment job");
    }
    let want = std::env::var("MEWPILOT_NATIVE_WORKER_TICKET").map_err(|_| "worker ticket absent")?;
    let (tx,rx) = std::sync::mpsc::sync_channel(1);
    thread::spawn(move || {
        let mut input = std::io::stdin().lock(); let mut bytes = [0;32]; let mut extra = [0;1];
        let ok = input.read_exact(&mut bytes).is_ok() && matches!(input.read(&mut extra), Ok(0)) && valid_ticket(&bytes,&want);
        let _ = tx.send(ok);
    });
    if rx.recv_timeout(Duration::from_secs(3)) != Ok(true) { return Err("worker ticket invalid or expired"); }
    Ok(())
}
pub fn worker() -> Result<()> {
    worker_ticket()?;
    let cfg = Config::load()?; let (source,guard,runs) = fixture(&cfg)?;
    std::env::remove_var("MEWPILOT_NATIVE_WORKER_TICKET");
    std::env::set_var("MEWPILOT_FIXTURE_SOURCE",&source);
    std::env::set_var("MEWPILOT_FIXTURE_GUARD",&guard);
    std::env::set_var("MEWPILOT_FIXTURE_RUNROOT",&runs);
    std::env::set_var("MEWPILOT_FIXTURE_PY",&cfg.python);
    std::env::set_var("MEWLITH_NATIVE_CONSENT_LAB","1");
    println!("Synthetic worker evidence: {}",runs.display());
    mewpilot_native_fixture::run_native_consent_lab()
}
struct Job(OwnedHandle);
impl Job {
    fn new() -> Result<Self> {
        let raw = unsafe { CreateJobObjectW(std::ptr::null(),std::ptr::null()) };
        if raw.is_null() { return Err("job creation failed"); }
        let owned = unsafe { OwnedHandle::from_raw_handle(raw) };
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if unsafe { SetInformationJobObject(owned.as_raw_handle(),JobObjectExtendedLimitInformation,
            (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),std::mem::size_of_val(&limits) as u32) } == 0 {
            return Err("job containment failed");
        }
        Ok(Self(owned))
    }
    fn assign(&self,child:&Child) -> Result<()> {
        if unsafe { AssignProcessToJobObject(self.0.as_raw_handle(),child.as_raw_handle()) } == 0 { return Err("worker job assignment failed"); }
        Ok(())
    }
    fn active(&self) -> Result<u32> {
        let mut info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION::default();
        if unsafe { QueryInformationJobObject(self.0.as_raw_handle(),JobObjectBasicAccountingInformation,
            (&mut info as *mut JOBOBJECT_BASIC_ACCOUNTING_INFORMATION).cast(),std::mem::size_of_val(&info) as u32,std::ptr::null_mut()) } == 0 {
            return Err("job status unavailable");
        }
        Ok(info.ActiveProcesses)
    }
    fn kill(&self) -> Result<()> {
        if unsafe { TerminateJobObject(self.0.as_raw_handle(),2) } == 0 { return Err("job termination failed"); }
        Ok(())
    }
}
struct Active { child: Child, job: Job, start: Instant, events: Option<fs::File> }
impl Active {
    fn spawn(cfg:&Config) -> Result<Self> {
        let job = Job::new()?; let secret = token()?; let logs = new_dir(&cfg.root,"shell-run")?;
        let mut events=fs::OpenOptions::new().write(true).create_new(true).open(logs.join("native-lifecycle.log")).map_err(|_|"log unavailable")?;
        events.write_all(b"native_menu_start_requested\n").and_then(|_|events.sync_data()).map_err(|_|"log unavailable")?;
        let stdout=fs::OpenOptions::new().write(true).create_new(true).open(logs.join("stdout.log")).map_err(|_|"log unavailable")?;
        let stderr=fs::OpenOptions::new().write(true).create_new(true).open(logs.join("stderr.log")).map_err(|_|"log unavailable")?;
        let exe=std::env::current_exe().map_err(|_|"native image unavailable")?;
        let mut cmd=Command::new(exe);
        cmd.arg("--synthetic-consent-lab").env_clear().current_dir(&logs)
            .env("MEWPILOT_NATIVE_WORKER_TICKET",digest(&secret))
            .stdin(Stdio::piped()).stdout(Stdio::from(stdout)).stderr(Stdio::from(stderr)).creation_flags(0x08000000);
        for k in ["SYSTEMROOT","WINDIR","LANG","LC_ALL"] { if let Some(v)=std::env::var_os(k){cmd.env(k,v);} }
        let mut child=cmd.spawn().map_err(|_|"worker launch failed")?;
        // Worker cannot pass its pipe gate before its parent assigns the job.
        if let Err(e)=job.assign(&child){let _=child.kill();let _=child.wait();return Err(e);}
        let mut active=Self{child,job,start:Instant::now(),events:Some(events)};
        if active.record("contained_worker_assigned").is_err(){let _=active.stop();return Err("log unavailable");}
        let sent=active.child.stdin.take().map(|mut p|p.write_all(&secret).is_ok()).unwrap_or(false);
        if !sent || active.record("private_worker_ticket_sent").is_err(){let _=active.stop();return Err("worker ticket delivery failed");}
        Ok(active)
    }
    fn record(&mut self,event:&str)->Result<()> {
        if let Some(f)=self.events.as_mut(){writeln!(f,"{event}").and_then(|_|f.sync_data()).map_err(|_|"log unavailable")?;}
        Ok(())
    }
    fn stop(&mut self)->Result<()> {
        let running=self.job.active()?!=0;
        if running{let _=self.record("contained_tree_stop_requested");self.job.kill()?;}
        let until=Instant::now()+Duration::from_secs(2);
        while Instant::now()<until {
            if self.child.try_wait().map_err(|_|"worker wait failed")?.is_some() && self.job.active()?==0 {
                if running{self.record("contained_tree_terminated")?;}
                return Ok(());
            }
            thread::sleep(Duration::from_millis(20));
        }
        Err("contained worker termination not confirmed")
    }
    fn poll(&mut self)->Option<Result<bool>> {
        if self.start.elapsed()>=LIMIT{let _=self.record("shell_deadline_expired");return Some(self.stop().and(Err("shell deadline expired")));}
        match self.child.try_wait(){
            Ok(Some(status))=>Some(match self.job.active(){
                Ok(0)=>self.record(if status.success(){"worker_verified_exit_0"}else{"worker_no_verified_read_exit"}).map(|_|status.success()),
                _=>{let _=self.stop();Err("worker tree did not stop cleanly")}
            }),
            Ok(None)=>None,
            Err(_)=>{let _=self.stop();Some(Err("worker status unavailable"))}
        }
    }
}
impl Drop for Active {fn drop(&mut self){let _=self.stop();}}

#[derive(Default)]
struct Controller{active:Option<Active>,closed:bool,generation:u64}
impl Controller{
    fn start(&mut self,cfg:&Config)->Result<()>{
        if self.closed || self.active.is_some(){return Err("already running or closed");}
        self.generation=self.generation.wrapping_add(1);self.active=Some(Active::spawn(cfg)?);Ok(())
    }
    fn tick(&mut self)->Option<(u64,&'static str)>{
        let result=self.active.as_mut()?.poll()?;self.active.take();
        Some((self.generation,match result{Ok(true)=>"Verified synthetic read; stopped",Ok(false)=>"Worker stopped; no verified read",Err(_)=>"Stopped; outcome not verified"}))
    }
    fn stop(&mut self)->Result<()>{
        self.generation=self.generation.wrapping_add(1);
        if let Some(mut active)=self.active.take(){active.stop()?;}Ok(())
    }
    fn close(&mut self)->Result<()>{self.closed=true;self.stop()}
}
fn title(app:&tauri::AppHandle,text:&str) {
    if let Some(w)=app.get_window(LABEL){let _=w.set_title(&format!("Mewlith | MewPilot isolated native test - {text}"));}
}
pub fn run()->Result<()> {
    let cfg=Arc::new(Config::load()?);let ui_dir=new_dir(&cfg.root,"native-ui")?;
    let state=Arc::new(Mutex::new(Controller::default()));
    let setup_state=state.clone();let menu_state=state.clone();let menu_cfg=cfg.clone();
    let mut context=tauri::generate_context!();
    context.config_mut().identifier="com.ymmiah.mewlith.mewpilotlab".into();
    context.config_mut().app.app_directories_override=Some(tauri::utils::config::AppDirectoriesOverride::Root(ui_dir));
    context.config_mut().app.with_global_tauri=false;
    let app=tauri::Builder::default()
        .setup(move|app|{
            let start=MenuItem::with_id(app,START,"Start one isolated test read",true,None::<&str>)?;
            let stop=MenuItem::with_id(app,STOP,"Stop test immediately",true,None::<&str>)?;
            let close=MenuItem::with_id(app,CLOSE,"Close isolated test",true,None::<&str>)?;
            let sub=Submenu::with_items(app,"MewPilot test",true,&[&start,&stop,&close])?;
            let menu=Menu::with_items(app,&[&sub])?;
            tauri::window::WindowBuilder::new(app,LABEL)
                .title("Mewlith | MewPilot isolated native test - Ready; use MewPilot test menu")
                .inner_size(920.0,420.0).menu(menu).build()?;
            let app=app.handle().clone();let state=setup_state.clone();
            thread::spawn(move||loop{
                let status={let Ok(mut c)=state.lock() else{return;};if c.closed{return;}c.tick()};
                if let Some((generation,status))=status{
                    let a=app.clone();let s=state.clone();
                    let _=app.run_on_main_thread(move||{
                        if let Ok(c)=s.lock(){if !c.closed&&c.generation==generation{title(&a,status);}}
                    });
                }
                thread::sleep(Duration::from_millis(150));
            });
            Ok(())
        })
        .on_menu_event(move|app,ev|{
            let Ok(mut c)=menu_state.lock() else{return;};
            match ev.id().as_ref(){
                START=>match c.start(&menu_cfg){Ok(())=>title(app,"Awaiting native consent (one synthetic file)"),
                    Err(_) if c.active.is_some()=>title(app,"Already running; use Stop"),Err(_)=>title(app,"Start refused; no worker")},
                STOP=>match c.stop(){Ok(())=>title(app,"Stopped; no further authority"),Err(_)=>title(app,"Stop requested; termination unconfirmed")},
                CLOSE=>{let _=c.close();drop(c);app.exit(0);}
                _=>{}
            }
        }).build(context).map_err(|_|"native lab shell could not start")?;
    app.run(move|_,event|{
        if matches!(event,RunEvent::ExitRequested{..}|RunEvent::Exit){if let Ok(mut c)=state.lock(){let _=c.close();}}
    });
    Ok(())
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn private_ticket_matches_exact_bytes(){
        let b=[7u8;32];let sha=digest(&b);
        assert!(valid_ticket(&b,&sha));assert!(!valid_ticket(&[8;32],&sha));
        assert!(!valid_ticket(&b[..31],&sha));assert!(!valid_ticket(&b,""));
    }
    #[test]fn closed_controller_cannot_open(){
        let cfg=Config{root:PathBuf::from("unavailable"),python:PathBuf::from("unavailable")};
        let mut c=Controller::default();assert!(c.close().is_ok());assert!(c.start(&cfg).is_err());assert!(c.active.is_none());
    }
    #[test]fn embedded_worker_imports_without_app_config(){
        let cfg=Config::load().unwrap();let (source,guard,runs)=fixture(&cfg).unwrap();
        let root=source.parent().unwrap();write_new(&root.join(".env"),b"MEWPILOT_TEST_SENTINEL=forbidden\n").unwrap();
        let path=std::env::join_paths([&guard,&source]).unwrap();
        let mut cmd=Command::new(&cfg.python);
        cmd.args(["-S","-B","-c","import sitecustomize; import mewlith.mewpilot_ipc,mewlith.mewpilot_readonly,os,sys; assert 'MEWPILOT_TEST_SENTINEL' not in os.environ; assert 'mewlith.config' not in sys.modules; print('embedded isolated worker import passed')"])
            .env_clear().current_dir(root).env("PYTHONPATH",path).env("FIXTURE_PORT","0")
            .env("FIXTURE_NETWORK_LOG",runs.join("network.log")).env("HOME",root).env("USERPROFILE",root).creation_flags(0x08000000);
        for k in ["SYSTEMROOT","WINDIR"]{if let Some(v)=std::env::var_os(k){cmd.env(k,v);}}
        let result=cmd.output().unwrap();assert!(result.status.success(),"{:?}",String::from_utf8_lossy(&result.stderr));
        assert!(String::from_utf8_lossy(&result.stdout).contains("embedded isolated worker import passed"));
    }
    #[test]fn job_child_fixture(){
        match std::env::var("MEWPILOT_JOB_TEST_ROLE").as_deref(){
            Ok("child")=>{
                let mut b=[0];std::io::stdin().read_exact(&mut b).unwrap();assert_eq!(b,[1]);
                let grandchild=Command::new(std::env::current_exe().unwrap())
                    .args(["--exact","native_shell::tests::job_child_fixture","--nocapture"])
                    .env("MEWPILOT_JOB_TEST_ROLE","grandchild")
                    .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
                    .creation_flags(0x08000000).spawn().unwrap();
                // Send the real spawned process ID, not an inferred job count.
                println!("\nMEWPILOT_GRANDCHILD_PID={}",grandchild.id());
                std::io::stdout().flush().unwrap();
                thread::sleep(Duration::from_secs(20));
            }
            Ok("grandchild")=>thread::sleep(Duration::from_secs(20)),
            _=>{}
        }
    }
    #[test]fn actual_windows_job_stops_contained_process_tree(){
        let job=Job::new().unwrap();let mut child=Command::new(std::env::current_exe().unwrap())
            .args(["--exact","native_shell::tests::job_child_fixture","--nocapture"])
            .env("MEWPILOT_JOB_TEST_ROLE","child").stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
            .creation_flags(0x08000000).spawn().unwrap();
        if let Err(e)=job.assign(&child){let _=child.kill();let _=child.wait();panic!("{e}");}
        child.stdin.take().unwrap().write_all(&[1]).unwrap();
        // A hosted runner can have additional processes within the job. Prove
        // both designated processes are actually members, using their handles,
        // without requiring exactly two entries in the accounting snapshot.
        use std::io::{BufRead, BufReader};
        use windows_sys::Win32::System::Threading::{OpenProcess, GetExitCodeProcess, PROCESS_QUERY_LIMITED_INFORMATION};
        let stdout=child.stdout.take().unwrap();
        let (tx,rx)=std::sync::mpsc::sync_channel(1);
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(std::result::Result::ok) {
                if let Some(pid)=line.trim().strip_prefix("MEWPILOT_GRANDCHILD_PID=") {
                    if let Ok(pid)=pid.parse::<u32>() { let _=tx.send(pid); return; }
                }
            }
        });
        let pid=rx.recv_timeout(Duration::from_secs(5)).expect("grandchild spawn was not confirmed");
        assert_ne!(pid,0);
        assert_ne!(pid,child.id());
        let raw=unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,0,pid) };
        assert!(!raw.is_null(),"could not open designated grandchild");
        let grandchild=unsafe { OwnedHandle::from_raw_handle(raw) };
        for handle in [child.as_raw_handle(),grandchild.as_raw_handle()] {
            let mut member=0;
            assert_ne!(unsafe { IsProcessInJob(handle,job.0.as_raw_handle(),&mut member) },0);
            assert_ne!(member,0,"designated process is not inside the controlled job");
            let mut exit_code=0;
            assert_ne!(unsafe { GetExitCodeProcess(handle,&mut exit_code) },0);
            assert_eq!(exit_code,259,"designated process exited before Stop"); // STILL_ACTIVE
        }
        assert!(job.active().unwrap()>=2);
        let active=Active{child,job,start:Instant::now(),events:None};
        let mut c=Controller{active:Some(active),closed:false,generation:1};
        let fake=Config{root:PathBuf::from("unavailable"),python:PathBuf::from("unavailable")};
        assert!(c.start(&fake).is_err());assert_eq!(c.generation,1);
        let mut active=c.active.take().unwrap();assert!(active.stop().is_ok());
        assert_eq!(active.job.active().unwrap(),0);
        assert_eq!(active.child.try_wait().unwrap().unwrap().code(),Some(2));
        let mut exit_code=0;
        assert_ne!(unsafe { GetExitCodeProcess(grandchild.as_raw_handle(),&mut exit_code) },0);
        assert_eq!(exit_code,2,"grandchild did not terminate with the job's Stop exit code");
    }
}
