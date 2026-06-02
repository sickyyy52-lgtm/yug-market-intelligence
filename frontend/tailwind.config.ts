import type { Config } from 'tailwindcss'

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#F6FAFD',
        paper: '#FFFFFF',
        'paper-soft': '#F6FAFD',
        panel: '#FFFFFF',
        'panel-muted': '#EEF5FA',
        'surface-gray': '#EAF2F8',
        'border-subtle': '#D9E8F3',
        'panel-border': '#D1E1EE',
        ink: '#0A1931',
        'text-secondary': '#1A3D63',
        brand: '#0A1931',
        'brand-secondary': '#1A3D63',
        'brand-accent': '#4A7FA7',
        navy: '#0A1931',
        accent: '#4A7FA7',
        success: '#1A3D63',
        warning: '#4A7FA7',
        danger: '#0A1931',
        bullish: {
          DEFAULT: '#0A1931',
          text: '#0A1931',
          bg: '#EEF5FA',
        },
        bearish: {
          DEFAULT: '#1A3D63',
          text: '#1A3D63',
          bg: '#E4EFF7',
        },
        neutral: {
          DEFAULT: '#4A7FA7',
          text: '#4A7FA7',
          bg: '#ECF4FA',
        },
        aside: {
          DEFAULT: '#1A3D63',
          text: '#1A3D63',
          bg: '#F6FAFD',
        },
      },
      fontFamily: {
        serif: ['Inter', 'system-ui', 'sans-serif'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      },
      spacing: {
        '4.5': '1.125rem',
        '18': '4.5rem',
      },
      maxWidth: {
        content: '720px',
        dashboard: '80rem',
      },
      transitionDuration: {
        '180': '180ms',
        '220': '220ms',
        '320': '320ms',
      },
      transitionTimingFunction: {
        smooth: 'cubic-bezier(0.2, 0.8, 0.2, 1)',
      },
      boxShadow: {
        soft: '0 6px 18px rgba(10, 25, 49, 0.05)',
        panel: '0 10px 24px rgba(10, 25, 49, 0.06)',
      },
      keyframes: {
        shimmer: {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
        },
        'fade-in': {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
        'page-in': {
          '0%': { opacity: '0', transform: 'translateY(6px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
      animation: {
        shimmer: 'shimmer 1.5s linear infinite',
        'fade-in': 'fade-in 200ms ease-out',
        'page-in': 'page-in 220ms cubic-bezier(0.2, 0.8, 0.2, 1)',
      },
    },
  },
  plugins: [],
}

export default config
