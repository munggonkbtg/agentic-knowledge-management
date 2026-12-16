import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { Icon } from "./Icon";
import { typeahead } from "./typeahead";

export interface Option<T extends string> {
  value: T;
  label: string;
  title?: string;
}

interface Props<T extends string> {
  label: string; // accessible name: the trigger is not inside a <label>, whose click would open it again
  value: T | "";
  options: readonly Option<T>[];
  onChange(value: T): void;
  placeholder?: string; // shown when no option has `value`
  disabled?: boolean;
  invalid?: boolean;
}

/**
 * A dropdown that opens on mouse down, not on click: it shows while the button is held, and releasing over an
 * option picks it. A normal click, touch and the keyboard (arrows, Home, End, typing, Enter, Escape) work too.
 */
export function Select<T extends string>({ label, value, options, onChange, placeholder, disabled, invalid }: Props<T>) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const pointer = useRef(""); // what pressed the trigger last: the click after a mouse press was handled already
  const typed = useRef({ text: "", at: 0 });
  const [place, setPlace] = useState<CSSProperties | null>(null); // null: closed
  const [active, setActive] = useState(0);
  const open = place !== null && !disabled;
  const selected = options.findIndex((o) => o.value === value);

  const close = () => setPlace(null);
  const show = () => {
    const r = trigger.current!.getBoundingClientRect();
    const below = window.innerHeight - r.bottom;
    const up = below < 240 && r.top > below;
    setActive(Math.max(0, selected));
    // fixed, so the scrolling details panel does not clip it
    setPlace({
      left: r.left,
      minWidth: r.width,
      maxWidth: window.innerWidth - r.left - 8,
      maxHeight: Math.min(360, (up ? r.top : below) - 12),
      ...(up ? { bottom: window.innerHeight - r.top + 4 } : { top: r.bottom + 4 }),
    });
  };
  const toggle = () => (open ? close() : show());
  const pick = (i: number) => {
    close();
    const o = options[i];
    if (o && o.value !== value) onChange(o.value);
  };

  // disabled while open (the panel is saving): close for good, or the list comes back by itself afterwards
  useEffect(() => {
    if (disabled) setPlace(null);
  }, [disabled]);

  useEffect(() => {
    if (!open) return;
    const outside = (e: Event) => {
      if (!root.current?.contains(e.target as Node)) close();
    };
    const scrolled = (e: Event) => {
      if (e.target !== list.current) close(); // the trigger moved away from the list
    };
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("scroll", scrolled, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("scroll", scrolled, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  // keep the active option in view; the list alone scrolls (scrollIntoView could move the panel and close it)
  useLayoutEffect(() => {
    const box = list.current;
    const el = box?.children[active] as HTMLElement | undefined;
    if (!open || !box || !el) return;
    if (el.offsetTop < box.scrollTop) box.scrollTop = el.offsetTop;
    else if (el.offsetTop + el.offsetHeight > box.scrollTop + box.clientHeight)
      box.scrollTop = el.offsetTop + el.offsetHeight - box.clientHeight;
  }, [open, active]);

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const last = options.length - 1;
    const move: Record<string, number> = {
      ArrowDown: Math.min(last, active + 1),
      ArrowUp: Math.max(0, active - 1),
      Home: 0,
      End: last,
    };
    const now = Date.now();
    const typing = e.key.length === 1 && (e.key !== " " || (open && typed.current.text !== "" && now - typed.current.at < 500));
    if (typing) {
      const text = (now - typed.current.at < 500 ? typed.current.text : "") + e.key;
      typed.current = { text, at: now };
      const from = open ? active : selected;
      if (!open) show();
      const hit = typeahead(options.map((o) => o.label), text, from);
      if (hit >= 0) setActive(hit);
    } else if (e.key === "Enter" || e.key === " ") {
      if (e.repeat) {
        // a held key would open and pick in turns
      } else if (open) pick(active);
      else show();
    } else if (e.key in move) {
      if (open) setActive(move[e.key]);
      else show();
    } else if (e.key === "Escape" && open) close();
    else return;
    e.preventDefault();
  };

  return (
    <div className="select" ref={root}>
      <button
        ref={trigger}
        type="button"
        role="combobox"
        className="select-trigger"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-activedescendant={open && options.length > 0 ? `${id}-${active}` : undefined}
        aria-invalid={invalid || undefined}
        title={options[selected]?.title}
        disabled={disabled}
        onPointerDown={(e) => {
          pointer.current = e.pointerType;
          if (e.pointerType === "mouse" && e.button === 0) toggle();
        }}
        onClick={(e) => {
          if (e.detail === 0 || pointer.current !== "mouse") toggle(); // touch, pen, assistive technology
        }}
        onKeyDown={onKeyDown}
        onKeyUp={(e) => e.key === " " && e.preventDefault()} // Firefox clicks on key up
        onBlur={close}
      >
        <span className="select-value">{options[selected]?.label ?? placeholder ?? ""}</span>
        <Icon name="chevron" />
      </button>
      {open && (
        <ul
          ref={list}
          id={id}
          role="listbox"
          aria-label={label}
          className="select-list"
          style={place}
          onMouseDown={(e) => e.preventDefault()} // focus stays on the trigger
        >
          {options.map((o, i) => (
            <li
              key={o.value}
              id={`${id}-${i}`}
              role="option"
              aria-selected={i === selected}
              className={i === active ? "active" : undefined}
              title={o.title}
              onPointerMove={() => setActive(i)}
              onPointerUp={(e) => e.pointerType === "mouse" && e.button === 0 && pick(i)}
              onClick={() => pick(i)} // touch: the mouse has picked and closed by now
            >
              <span>{o.label}</span>
              {i === selected && <Icon name="check" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
