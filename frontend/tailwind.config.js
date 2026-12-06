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
          "-apple-system",
          "sans-serif",
        ],
      },
      colors: {
        sysu: {
          50: "#eef8f5",
          100: "#d5ede6",
          200: "#aedbce",
          500: "#147a60",
          600: "#0d5c46",
          700: "#094937",
          800: "#073b2d",
          900: "#052d22",
        },
      },
    },
  },
  plugins: [],
};
