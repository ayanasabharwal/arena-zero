import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          950: "#07090d",
          900: "#0b0e14",
          850: "#10141c",
          800: "#151a24",
          700: "#1e2532",
          600: "#2a3343",
          500: "#3a4558",
          400: "#5b677c",
          300: "#8592a6",
          200: "#b4bfcf",
          100: "#dde3ec",
        },
        buy: { DEFAULT: "#22c55e", dim: "#14532d" },
        sell: { DEFAULT: "#ef4444", dim: "#7f1d1d" },
        alert: { DEFAULT: "#f59e0b", dim: "#78350f" },
      },
      fontFamily: {
        sans: ["var(--font-inter)", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["var(--font-display)", "var(--font-inter)", "ui-sans-serif", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      keyframes: {
        "fade-up": {
          from: { opacity: "0", transform: "translateY(12px)" },
          to: { opacity: "1", transform: "none" },
        },
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "slide-down": {
          from: { opacity: "0", transform: "translateY(-100%)" },
          to: { opacity: "1", transform: "none" },
        },
        "flash-buy": {
          from: { backgroundColor: "rgb(34 197 94 / 0.25)" },
          to: { backgroundColor: "transparent" },
        },
        "flash-sell": {
          from: { backgroundColor: "rgb(239 68 68 / 0.25)" },
          to: { backgroundColor: "transparent" },
        },
        glow: {
          "0%, 100%": { opacity: "0.55", transform: "scale(1)" },
          "50%": { opacity: "0.85", transform: "scale(1.08)" },
        },
      },
      animation: {
        "fade-up": "fade-up 0.5s cubic-bezier(0.2, 0.7, 0.2, 1) both",
        "fade-in": "fade-in 0.4s ease both",
        page: "fade-up 0.35s cubic-bezier(0.2, 0.7, 0.2, 1) both",
        "slide-down": "slide-down 0.35s cubic-bezier(0.2, 0.7, 0.2, 1) both",
        "flash-buy": "flash-buy 0.9s ease-out",
        "flash-sell": "flash-sell 0.9s ease-out",
        glow: "glow 9s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};

export default config;
