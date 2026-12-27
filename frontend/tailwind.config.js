/** @type {import('tailwindcss').Config} */

/** Solid token colour: `--<name>-rgb` is a space-separated triplet in index.css. */
const rgb = (name) => `rgb(var(--${name}-rgb) / <alpha-value>)`;

/**
 * Translucent token colour (dividers / hover wash): the token already carries a
 * base alpha (`--line-a`, `--hover-a`), and an opacity modifier scales it, so
 * `border-line/60` means "60% of a normal divider", not 60% opaque slate.
 */
const scaled = (name, alphaVar) =>
  `rgb(var(--${name}-rgb) / calc(var(--${alphaVar}) * <alpha-value>))`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        bg: {
          DEFAULT: rgb("bg"),
        },
        card: rgb("card"),
        subtle: rgb("subtle"),
        hover: scaled("line", "hover-a"),
        border: scaled("line", "line-a"),
        line: {
          DEFAULT: scaled("line", "line-a"),
          strong: scaled("line", "line-strong-a"),
        },
        fg: rgb("fg"),
        muted: rgb("muted"),
        brand: {
          DEFAULT: rgb("brand"),
          hover: rgb("brand-hover"),
        },
        "on-brand": rgb("on-brand"),
        pos: {
          DEFAULT: rgb("pos"),
          strong: rgb("pos-strong"),
        },
        neg: {
          DEFAULT: rgb("neg"),
          strong: rgb("neg-strong"),
        },
        warn: {
          DEFAULT: rgb("warn"),
          strong: rgb("warn-strong"),
        },
        info: rgb("info"),
        "table-sticky": "var(--table-sticky-bg)",
        "table-body": "var(--table-body-bg)",
      },
      /* Preflight default for borders/dividers with no colour class (was gray-200,
         which rendered as a bright line in dark mode). */
      borderColor: {
        DEFAULT: "var(--border)",
      },
      fontSize: {
        "2xs": ["11px", { lineHeight: "14px", letterSpacing: "0.02em" }],
        /** Dense-table body size (13/18); Tailwind's text-sm (14/20) is left untouched. */
        dense: ["13px", { lineHeight: "18px" }],
      },
      boxShadow: {
        e1: "var(--shadow-e1)",
        e2: "var(--shadow-e2)",
        e3: "var(--shadow-e3)",
        sticky: "var(--shadow-sticky)",
        "glass-card": "inset 0 1px 0 var(--glass-card-shine), var(--glass-card-shadow)",
        "glass-chrome": "inset 0 1px 0 var(--glass-chrome-shine), var(--glass-chrome-shadow)",
        "glass-popover": "inset 0 1px 0 var(--glass-popover-shine), var(--glass-popover-shadow)",
        "glass-modal": "inset 0 1px 0 var(--glass-modal-shine), var(--glass-modal-shadow)",
      },
      zIndex: {
        sticky: "10",
        header: "30",
        dropdown: "40",
        overlay: "50",
        modal: "60",
        popover: "70",
        sheet: "80",
        toast: "90",
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "Helvetica",
          "Arial",
          "sans-serif",
        ],
      },
    },
  },
  plugins: [],
};
