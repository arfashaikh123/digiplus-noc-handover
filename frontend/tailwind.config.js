/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Light-but-tinted DigiPlus theme: lavender mist surfaces (never pure white),
        // deep violet + electric blue brand accents, sky-700 for readable "cyan" text.
        ink: "#e9e8f8",
        panel: "#f6f5ff",
        panel2: "#e6e3ff",
        line: "#cfcbf2",
        brand: {
          violet: "#6d28d9",
          purple: "#7c3aed",
          indigo: "#4f46e5",
          blue: "#2f3bff",
          sky: "#0284c7",
          magenta: "#c026d3",
        },
        // Legacy semantic aliases used across views (tuned for light surfaces)
        moss: "#047857",
        cyan: "#0369a1",
        amberx: "#b45309",
        danger: "#e11d48",
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["Space Grotesk", "Inter", "ui-sans-serif", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      boxShadow: {
        glow: "0 0 0 1px rgba(124,58,237,0.16), 0 14px 36px -18px rgba(109,40,217,0.45)",
        card: "0 8px 28px -16px rgba(76,29,149,0.22)",
      },
      backgroundImage: {
        "brand-gradient": "linear-gradient(100deg, #2f3bff 0%, #6d28d9 48%, #c026d3 105%)",
        "brand-soft": "linear-gradient(120deg, rgba(47,59,255,0.14), rgba(124,58,237,0.13) 55%, rgba(192,38,211,0.10))",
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
