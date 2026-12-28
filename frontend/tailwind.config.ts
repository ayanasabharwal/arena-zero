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
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;
