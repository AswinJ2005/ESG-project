/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        aurora: {
          bg: "#0B1020",
          sidebar: "#121C32",
          card: "#172640",
          cyan: "#20D9C0",
          purple: "#9275FF",
          lime: "#B8F36B",
        },
      },
    },
  },
  plugins: [],
};
