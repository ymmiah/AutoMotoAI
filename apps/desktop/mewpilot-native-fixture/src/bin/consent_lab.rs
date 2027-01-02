fn main(){
    #[cfg(windows)]
    if let Err(reason)=mewpilot_native_fixture::run_native_consent_lab(){
        eprintln!("STOPPED: {reason}. No further action authorised.");
        std::process::exit(2);
    }
    #[cfg(not(windows))]
    {
        eprintln!("Native human consent lab unavailable on this platform; no worker started.");
        std::process::exit(2);
    }
}
