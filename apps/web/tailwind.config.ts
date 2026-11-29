import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        muted: { DEFAULT: "hsl(var(--muted))", foreground: "hsl(var(--muted-foreground))" },
        card: { DEFAULT: "hsl(var(--card))", foreground: "hsl(var(--foreground))" },
        primary: { DEFAULT: "hsl(var(--primary))", foreground: "hsl(var(--primary-foreground))" },
        accent: { DEFAULT: "hsl(var(--accent))", foreground: "hsl(var(--foreground))" },
        destructive: { DEFAULT: "hsl(var(--destructive))", foreground: "hsl(0 0% 100%)" },
        warning: "hsl(var(--warning))",
        success: "hsl(var(--success))",
        // Patient app (J5.1): iOS-style system colours. Each colour has one meaning:
        // teal = Anshin / primary action, green = call or confirmed, orange = waiting or
        // attention, blue = change, indigo = medicines, red = something went wrong.
        ios: {
          bg: "#F2F2F7",
          label: "#1C1C1E",
          secondary: "#6E6E73",
          tertiary: "#AEAEB2",
          separator: "#E5E5EA",
          fill: "#EFEFF4",
          teal: "#0E8C7F",
          "teal-soft": "#E3F4F1",
          green: "#34C759",
          "green-soft": "#E6F8EA",
          orange: "#FF9500",
          "orange-soft": "#FFF3E0",
          blue: "#007AFF",
          "blue-soft": "#E5F1FF",
          indigo: "#5856D6",
          "indigo-soft": "#EEEEFC",
          red: "#FF3B30",
          "red-soft": "#FFEBEA",
        },
      },
      borderRadius: { lg: "0.75rem", md: "0.5rem", sm: "0.375rem" },
      fontFamily: {
        sans: [
          "var(--font-latin)",
          "var(--font-kannada)",
          "var(--font-devanagari)",
          "Noto Sans",
          "Noto Sans Kannada",
          "Noto Sans Devanagari",
          "system-ui",
          "sans-serif",
        ],
      },
    },
  },
  plugins: [],
};

export default config;
