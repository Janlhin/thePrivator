import { closeWindow, minimizeWindow, toggleMaximizeWindow } from "../windowControls";
import { useT } from "../i18n";
import styles from "./WindowChrome.module.css";

/**
 * The frameless title bar.
 *
 * The window controls sit OUTSIDE the drag region on purpose: a button inside it
 * would start a window drag on press instead of firing.
 *
 * The drag region is declared with `data-tauri-drag-region="deep"` rather than a
 * bare attribute plus a React mousedown handler. A bare attribute only drags on
 * direct hits, so the logo and the title text were dead zones, and calling
 * `startDragging()` from the handler duplicated Tauri's own invocation. On
 * Windows the second call lands on a window already in its move loop and tao's
 * `dragging` guard is left set, after which every later drag is ignored until the
 * app restarts. One path, handled by Tauri, is the whole point of `deep`.
 */
export function WindowChrome() {
  const t = useT();

  return (
    <header className={styles.chrome} aria-label={t("ThePrivator window chrome")}>
      <div className={styles.dragRegion} data-tauri-drag-region="deep" aria-label={t("Window drag region")}>
        <img className={styles.mark} src="/favicon.svg" alt="" draggable={false} />
        <span className={styles.title}>ThePrivator</span>
      </div>
      <div className={styles.controls}>
        <button
          type="button"
          className={styles.control}
          aria-label={t("Minimize window")}
          onClick={() => void minimizeWindow()}
        >
          <span aria-hidden="true">&#x2500;</span>
        </button>
        <button
          type="button"
          className={styles.control}
          aria-label={t("Maximize or restore window")}
          onClick={() => void toggleMaximizeWindow()}
        >
          <span aria-hidden="true">&#x25A1;</span>
        </button>
        <button
          type="button"
          className={`${styles.control} ${styles.close}`}
          aria-label={t("Close window")}
          onClick={() => void closeWindow()}
        >
          <span aria-hidden="true">&#x2715;</span>
        </button>
      </div>
    </header>
  );
}
