import { type CSSProperties, type KeyboardEvent, useCallback, useEffect, useId, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nContext";

interface UserMenuProps {
  username: string;
  signingOut: boolean;
  isSettingsActive?: boolean;
  isWebhooksActive?: boolean;
  onOpenSettings: () => void;
  onOpenWebhooks: () => void;
  onLogout: (allDevices: boolean) => void;
}

function getInitials(username: string): string {
  const cleaned = username.trim();
  if (!cleaned) return "U";
  const parts = cleaned.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function UserMenu({
  username,
  signingOut,
  isSettingsActive = false,
  isWebhooksActive = false,
  onOpenSettings,
  onOpenWebhooks,
  onLogout,
}: UserMenuProps) {
  const { t } = useI18n();
  const reactId = useId();
  const safeId = reactId.replace(/[^a-zA-Z0-9_-]/g, "");
  const triggerId = `user-menu-trigger-${safeId}`;
  const menuId = `user-menu-popover-${safeId}`;
  const anchorName = `--vp-user-menu-${safeId}`;

  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const menuGroupRef = useRef<HTMLDivElement>(null);
  const enterOnOpenRef = useRef(false);

  const [open, setOpen] = useState(false);

  const supportsPopover =
    typeof HTMLElement !== "undefined" && Object.hasOwn(HTMLElement.prototype, "popover");

  const getEnabledItems = useCallback((): HTMLButtonElement[] => {
    const group = menuGroupRef.current;
    if (!group) return [];
    return Array.from(group.querySelectorAll<HTMLButtonElement>("button")).filter(
      (btn) => !btn.disabled && btn.getAttribute("aria-disabled") !== "true",
    );
  }, []);

  const positionFallback = useCallback(() => {
    const trigger = triggerRef.current;
    const popover = popoverRef.current;
    if (!trigger || !popover) return;
    if (typeof CSS !== "undefined" && CSS.supports("position-area: block-end")) {
      return;
    }
    const triggerRect = trigger.getBoundingClientRect();
    const menuWidth = popover.offsetWidth || 240;
    const menuHeight = popover.offsetHeight || 200;
    const gap = 8;

    let left = triggerRect.right - menuWidth;
    left = Math.max(8, Math.min(left, window.innerWidth - menuWidth - 8));

    let top = triggerRect.bottom + gap;
    if (top + menuHeight > window.innerHeight - 8) {
      top = Math.max(8, triggerRect.top - menuHeight - gap);
    }

    popover.style.left = `${left}px`;
    popover.style.top = `${top}px`;
  }, []);

  const closeMenu = useCallback(
    (restoreFocus = false) => {
      const popover = popoverRef.current;
      if (supportsPopover && popover) {
        try {
          if (popover.matches(":popover-open")) {
            popover.hidePopover();
          }
        } catch {
          // Ignore if already closed
        }
      } else {
        setOpen(false);
      }
      if (restoreFocus) {
        triggerRef.current?.focus();
      }
    },
    [supportsPopover],
  );

  const openMenu = useCallback(
    (focusFirst: boolean) => {
      enterOnOpenRef.current = focusFirst;
      const popover = popoverRef.current;
      if (supportsPopover && popover) {
        try {
          if (!popover.matches(":popover-open")) {
            popover.showPopover();
          }
        } catch {
          setOpen(true);
        }
      } else {
        setOpen(true);
      }
    },
    [supportsPopover],
  );

  const toggleMenu = useCallback(
    (focusFirst: boolean) => {
      if (open) {
        closeMenu(false);
      } else {
        openMenu(focusFirst);
      }
    },
    [open, closeMenu, openMenu],
  );

  useEffect(() => {
    const popover = popoverRef.current;
    if (!popover || !supportsPopover) return;

    function handleToggle(event: Event) {
      const toggleEvent = event as ToggleEvent;
      const isNowOpen = toggleEvent.newState === "open";
      setOpen(isNowOpen);
      if (isNowOpen) {
        requestAnimationFrame(() => {
          positionFallback();
          if (enterOnOpenRef.current) {
            enterOnOpenRef.current = false;
            const items = getEnabledItems();
            items[0]?.focus({ preventScroll: true });
          }
        });
      } else {
        enterOnOpenRef.current = false;
      }
    }

    popover.addEventListener("toggle", handleToggle);
    return () => popover.removeEventListener("toggle", handleToggle);
  }, [supportsPopover, positionFallback, getEnabledItems]);

  useEffect(() => {
    if (!open || supportsPopover) return;
    requestAnimationFrame(() => {
      positionFallback();
      if (enterOnOpenRef.current) {
        enterOnOpenRef.current = false;
        getEnabledItems()[0]?.focus({ preventScroll: true });
      }
    });

    function handleOutsidePointer(event: PointerEvent) {
      const target = event.target as Node | null;
      if (
        target &&
        !popoverRef.current?.contains(target) &&
        !triggerRef.current?.contains(target)
      ) {
        setOpen(false);
      }
    }

    function handleEscape(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    }

    document.addEventListener("pointerdown", handleOutsidePointer);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("pointerdown", handleOutsidePointer);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open, supportsPopover, positionFallback, getEnabledItems]);

  useEffect(() => {
    if (!open) return;
    function handleResize() {
      positionFallback();
    }
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [open, positionFallback]);

  useEffect(() => {
    const group = menuGroupRef.current;
    if (!group || "focusGroup" in HTMLElement.prototype) return;

    group.setAttribute("role", "menu");
    group.querySelectorAll<HTMLButtonElement>("button:not([role])").forEach((item) => {
      item.setAttribute("role", "menuitem");
    });
  }, []);

  function handleTriggerKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        openMenu(true);
      } else {
        getEnabledItems()[0]?.focus({ preventScroll: true });
      }
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      toggleMenu(true);
    }
  }

  function handleMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      closeMenu(true);
      return;
    }
    if (event.key === "Tab") {
      closeMenu(false);
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      return;
    }
    const items = getEnabledItems();
    if (items.length === 0) return;

    const currentIndex = items.indexOf(document.activeElement as HTMLButtonElement);
    let nextIndex = 0;
    if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = items.length - 1;
    } else if (currentIndex < 0) {
      nextIndex = 0;
    } else {
      const delta = event.key === "ArrowUp" ? -1 : 1;
      nextIndex = (currentIndex + delta + items.length) % items.length;
    }
    event.preventDefault();
    items[nextIndex]?.focus({ preventScroll: true });
  }

  const initials = getInitials(username);
  const triggerStyle = { anchorName } as CSSProperties;
  const popoverStyle = {
    positionAnchor: anchorName,
    ...(supportsPopover ? {} : { display: open ? "block" : "none" }),
  } as CSSProperties;

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        style={triggerStyle}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={t("common.user_menu.aria_label", { username })}
        onClick={() => toggleMenu(false)}
        onKeyDown={handleTriggerKeyDown}
        className={`flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-vp-accent to-vp-accent-dark text-xs font-bold tracking-wide text-white shadow-sm ring-2 transition focus:outline-none focus-visible:ring-vp-accent ${
          open
            ? "ring-vp-accent ring-offset-2 ring-offset-vp-surface"
            : "ring-vp-border-strong hover:ring-vp-accent/70"
        }`}
      >
        {initials}
      </button>

      <div
        ref={popoverRef}
        id={menuId}
        popover="auto"
        style={popoverStyle}
        className="vp-user-menu-popover z-50 w-60 rounded-xl border border-vp-border-strong bg-vp-surface p-1.5 text-vp-text shadow-2xl"
      >
        <div
          ref={menuGroupRef}
          aria-labelledby={triggerId}
          onKeyDown={handleMenuKeyDown}
          {...({ focusgroup: "menu nomemory" } as Record<string, string>)}
        >
          <div className="flex items-center gap-3 px-2.5 py-2">
            <div
              aria-hidden="true"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-vp-accent to-vp-accent-dark text-xs font-bold text-white"
            >
              {initials}
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-vp-text">{username}</p>
              <p className="text-xs text-vp-muted">{t("common.user_menu.role_admin")}</p>
            </div>
          </div>

          <hr aria-hidden="true" className="my-1.5 border-vp-border" />

          <button
            type="button"
            aria-current={isSettingsActive ? "page" : undefined}
            onClick={() => {
              closeMenu(false);
              onOpenSettings();
            }}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm transition focus:outline-none ${
              isSettingsActive
                ? "bg-vp-accent-soft font-medium text-vp-accent focus:bg-vp-accent-soft"
                : "text-vp-text-secondary hover:bg-vp-elevated hover:text-vp-text focus:bg-vp-elevated focus:text-vp-text"
            }`}
          >
            <svg
              aria-hidden="true"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              className={`h-4 w-4 shrink-0 ${isSettingsActive ? "text-vp-accent" : "text-vp-muted"}`}
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 0 0 2.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 0 0 1.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 0 0-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 0 0-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 0 0-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 0 0-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 0 0 1.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065Z"
              />
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
                transform="translate(-2 -2)"
              />
            </svg>
            <span>{t("common.user_menu.settings")}</span>
          </button>

          <button
            type="button"
            aria-current={isWebhooksActive ? "page" : undefined}
            onClick={() => {
              closeMenu(false);
              onOpenWebhooks();
            }}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm transition focus:outline-none ${
              isWebhooksActive
                ? "bg-vp-accent-soft font-medium text-vp-accent focus:bg-vp-accent-soft"
                : "text-vp-text-secondary hover:bg-vp-elevated hover:text-vp-text focus:bg-vp-elevated focus:text-vp-text"
            }`}
          >
            <svg
              aria-hidden="true"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              className={`h-4 w-4 shrink-0 ${isWebhooksActive ? "text-vp-accent" : "text-vp-muted"}`}
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M15 17H5l1.4-1.4A2 2 0 0 0 7 14.2V10a5 5 0 0 1 10 0v4.2a2 2 0 0 0 .6 1.4L19 17h-4Zm-3.5 0a1.5 1.5 0 0 1-3 0"
                transform="translate(-2 -1.5) scale(0.95)"
              />
            </svg>
            <span>{t("common.user_menu.system_webhooks")}</span>
          </button>

          <hr aria-hidden="true" className="my-1.5 border-vp-border" />

          <button
            type="button"
            disabled={signingOut}
            onClick={() => {
              closeMenu(false);
              onLogout(false);
            }}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text focus:bg-vp-elevated focus:text-vp-text focus:outline-none disabled:opacity-50"
          >
            <svg
              aria-hidden="true"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              className="h-4 w-4 shrink-0 text-vp-muted"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M13 4.5V3.75A1.75 1.75 0 0 0 11.25 2h-6.5A1.75 1.75 0 0 0 3 3.75v12.5C3 17.216 3.784 18 4.75 18h6.5A1.75 1.75 0 0 0 13 16.25V15.5M8.5 10H18m0 0-2.75-2.75M18 10l-2.75 2.75"
              />
            </svg>
            <span>{t("common.user_menu.sign_out")}</span>
          </button>

          <button
            type="button"
            disabled={signingOut}
            onClick={() => {
              closeMenu(false);
              onLogout(true);
            }}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm text-rose-600 transition hover:bg-rose-500/12 focus:bg-rose-500/12 focus:outline-none disabled:opacity-50 dark:text-rose-300"
          >
            <svg
              aria-hidden="true"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              className="h-4 w-4 shrink-0"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M9 12.75 11.25 15 15 9.75M4.5 5.25h11a1.5 1.5 0 0 1 1.5 1.5v6.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 13.25v-6.5a1.5 1.5 0 0 1 1.5-1.5Z"
              />
            </svg>
            <span>{t("common.user_menu.sign_out_all")}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
