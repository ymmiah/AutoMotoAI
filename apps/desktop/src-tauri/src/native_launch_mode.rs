//! Explicit developer-only native test modes. Normal startup has no lab authority.
#[derive(Debug, PartialEq, Eq)]
pub enum Mode { Normal, Shell, Worker, Reject }

pub fn classify(args: &[String], capable: bool) -> Mode {
    const SHELL: &str = "--mewpilot-native-shell-lab";
    const WORKER: &str = "--synthetic-consent-lab";
    if !args.iter().any(|a| a == SHELL || a == WORKER) { return Mode::Normal; }
    if !capable || args.len() != 1 { return Mode::Reject; }
    match args[0].as_str() { SHELL => Mode::Shell, WORKER => Mode::Worker, _ => Mode::Reject }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn args(a: &[&str]) -> Vec<String> { a.iter().map(|x| x.to_string()).collect() }
    #[test]
    fn defaults_and_mixed_arguments_fail_closed() {
        assert_eq!(classify(&args(&[]), false), Mode::Normal);
        assert_eq!(classify(&args(&["--local"]), true), Mode::Normal);
        for flag in ["--mewpilot-native-shell-lab", "--synthetic-consent-lab"] {
            assert_eq!(classify(&args(&[flag]), false), Mode::Reject);
            assert_eq!(classify(&args(&[flag, "--local"]), true), Mode::Reject);
            assert_eq!(classify(&args(&[flag, flag]), true), Mode::Reject);
        }
        assert_eq!(classify(&args(&["--mewpilot-native-shell-lab"]), true), Mode::Shell);
        assert_eq!(classify(&args(&["--synthetic-consent-lab"]), true), Mode::Worker);
    }
}
