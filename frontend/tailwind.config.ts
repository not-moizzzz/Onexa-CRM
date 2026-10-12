import type { Config } from "tailwindcss";

// CUIBEX brand: navy wordmark + the green / red / yellow cube.
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "sans-serif"],
      },
      colors: {
        // Navy from the CUIBEX wordmark
        brand: {
          50: "#eef3f9",
          100: "#d9e4f1",
          200: "#b5c9e2",
          300: "#88a7cf",
          400: "#5a81b6",
          500: "#35619b",
          600: "#1d4a80",
          700: "#163b68",
          800: "#122f52",
          900: "#0d2440",
          950: "#081931",
        },
        // Cube faces
        cube: {
          green: "#2f9e52",
          "green-dark": "#1e7b3f",
          "green-light": "#e8f6ec",
          red: "#dc3340",
          "red-dark": "#b8222e",
          "red-light": "#fdecee",
          yellow: "#f6c51b",
          "yellow-dark": "#c99a06",
          "yellow-light": "#fff8e1",
        },
      },
      boxShadow: {
        card: "0 1px 2px rgba(13, 36, 64, 0.04), 0 4px 16px -4px rgba(13, 36, 64, 0.08)",
        lift: "0 2px 4px rgba(13, 36, 64, 0.06), 0 12px 28px -8px rgba(13, 36, 64, 0.18)",
      },
    },
  },
  plugins: [],
};

export default config;
