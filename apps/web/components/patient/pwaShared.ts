/** PWA constants shared by the patient layout (a server component) and Pwa.tsx (task C-02). */

export const DISMISS_KEY = "anshin.pwa.dismissed";

/**
 * Inline, before React loads: Chrome can fire `beforeinstallprompt` before hydration, and
 * the event is not fired again. Keep it, unless the card was dismissed (then Chrome shows
 * its own install banner).
 */
export const CATCH_INSTALL_PROMPT = `addEventListener("beforeinstallprompt",function(e){try{if(localStorage.getItem("${DISMISS_KEY}")==="1")return}catch(_){}e.preventDefault();window.__anshinInstall=e;dispatchEvent(new Event("anshin-install"))});`;

/** Tailwind classes that hide an element when the app runs installed. */
export const HIDE_INSTALLED =
  "[@media(display-mode:standalone)]:hidden [[data-standalone]_&]:hidden";
