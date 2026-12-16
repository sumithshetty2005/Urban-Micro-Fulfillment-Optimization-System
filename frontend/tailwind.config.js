/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        warm: {
          sidebar: '#FBF6F5',
          canvas: '#FAFAFA',
          border: '#EBEBEB',
          ink: '#18181B',
          muted: '#71717A',
        },
        sky: {
          accent: '#3B82F6',
          soft: '#EBF3FE',
        },
      },
      fontFamily: {
        sans: ['Plus Jakarta Sans', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },
      borderRadius: {
        'nebula-card': '1rem',
        'nebula-control': '0.5rem',
      },
      spacing: {
        'nebula-base': '8px',
        'nebula-gap': '16px',
        'nebula-card': '24px',
        'nebula-section': '80px',
      },
      boxShadow: {
        'glow-indigo': '0 1px 3px rgba(0, 0, 0, 0.03)',
        'nebula-shadow': '0 1px 3px rgba(0, 0, 0, 0.03)',
      }
    },
  },
  plugins: [],
}
