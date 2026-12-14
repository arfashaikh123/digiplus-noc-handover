/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // DigiPlus brand (2024 identity by Landor): deep violet + electric blue
        // with a sky accent taken from the "plus" mark.
        ink: "#05050f",
        panel: "#0b0a1f",
        panel2: "#12102a",
        line: "#26244d",
        brand: {
          violet: "#6d28d9",
          purple: "#7c3aed",
          indigo: "#4f46e5",
          blue: "#2f3bff",
          sky: "#38bdf8",
          magenta: "#d946ef",
        },
        // Legacy semantic aliases used across views
        moss: "#34d399",
        cyan: "#38bdf8",
        amberx: "#fbbf24",
        danger: "#fb7185",
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["Space Grotesk", "Inter", "ui-sans-serif", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      boxShadow: {
        glow: "0 0 0 1px rgba(124,58,237,0.18), 0 14px 44px -18px rgba(124,58,237,0.55)",
        card: "0 10px 34px -16px rgba(0,0,0,0.65)",
      },
      backgroundImage: {
        "brand-gradient": "linear-gradient(100deg, #2f3bff 0%, #6d28d9 48%, #d946ef 105%)",
        "brand-soft": "linear-gradient(120deg, rgba(47,59,255,0.16), rgba(124,58,237,0.14) 55%, rgba(217,70,239,0.10))",
      },
      animation: {
        "spin-slow": "spin 14s linear infinite",
        "pulse-dot": "pulseDot 1.8s ease-in-out infinite",
        shimmer: "shimmer 1.6s linear infinite",
      },
      keyframes: {
        pulseDot: {
          "0%, 100%": { opacity: "1", transform: "scale(1)" },
          "50%": { opacity: "0.45", transform: "scale(0.78)" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-400px 0" },
          "100%": { backgroundPosition: "400px 0" },
        },
      },
    },
  },
  plugins: [],
};
