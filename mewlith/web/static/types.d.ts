// Window globals the app modules rely on (MEW-02 checkJs ratchet).
// The libraries are vendored scripts loaded before app.js; the hooks are
// registered by app.js/app-about.js/app-external.js for other surfaces.
interface Window {
  MewlithTheme?: any;
  MewlithProgress?: any;
  DOMPurify?: any;
  marked?: any;
  hljs?: any;
  __TAURI__?: any;
  __TAURI_INTERNALS__?: any;
  __mewlithOpenExternal?: (url: string) => void;
  __mewlithDevConfirmLeave?: () => boolean;
  __mewlithSettingsShellMs?: number;
  mewlithAbout?: () => void;
  mewlithUpdates?: () => void;
}
declare const DOMPurify: any;
declare const marked: any;
declare const hljs: any;

