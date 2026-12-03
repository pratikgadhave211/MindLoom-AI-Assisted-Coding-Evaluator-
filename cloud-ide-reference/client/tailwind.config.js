/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        ide: {
          bg: '#0b0b0c',
          sidebar: '#141513',
          panel: '#10110f',
          border: '#30322d',
          borderLight: '#494c42',
          text: '#f1f1eb',
          textMuted: '#a4a79c',
          textSubtle: '#85897d',
          accent: '#c6f432',
          accentHover: '#d7ff62',
          accentDim: '#c6f43220',
          success: '#c6f432',
          warning: '#f9e2af',
          error: '#f38ba8',
          surface: '#171915',
          surfaceHover: '#30322d',
          overlay: '#141513',
          lavender: '#b4befe',
          mauve: '#cba6f7',
          peach: '#fab387',
          teal: '#94e2d5',
        }
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'Cascadia Code', 'Consolas', 'monospace'],
      },
      boxShadow: {
        'glow': '0 0 12px rgba(198, 244, 50, 0.12)',
        'glow-lg': '0 0 24px rgba(198, 244, 50, 0.18)',
        'panel': '0 4px 24px rgba(0, 0, 0, 0.4)',
        'float': '0 8px 32px rgba(0, 0, 0, 0.5)',
      },
      backgroundImage: {
        'gradient-accent': 'linear-gradient(135deg, #c6f432, #d7ff62)',
        'gradient-subtle': 'linear-gradient(180deg, #171915 0%, #141513 100%)',
      }
    },
  },
  plugins: [],
};
