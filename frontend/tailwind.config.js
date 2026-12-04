/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          "Inter",
          "PingFang SC",
          "Hiragino Sans GB",
          "Microsoft YaHei",
          "system-ui",
          "sans-serif",
        ],
      },
      colors: {
        sysu: {
          50: "#eff7f4",
          100: "#d8ede5",
          600: "#0d5c46",
          700: "#094937",
          800: "#073b2d",
        },
      },
    },
  },
  plugins: [],
};
