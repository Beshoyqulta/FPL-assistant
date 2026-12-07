import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        pitch: {
          500: "#15803d",
          600: "#166534",
          700: "#14532d",
        },
        fpl: {
          purple: "#37003c",
          green: "#00ff87",
          cyan: "#04f5ff",
        },
      },
    },
  },
  plugins: [],
};

export default config;
