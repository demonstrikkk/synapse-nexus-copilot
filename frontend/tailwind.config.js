/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // Night-shift instrumentation: a green-black felt ground, bone ink,
        // brass for the mechanism, verdigris for what has been verified,
        // oxblood for what was refused or failed.
        ink: {
          950: '#080a09',
          900: '#0a0d0b',
          850: '#0d110e',
          800: '#101411',
          750: '#141a15',
          700: '#1a211b',
          600: '#232b24',
          500: '#333d35',
        },
        bone: {
          50: '#f6f2e7',
          100: '#e8e2d3',
          200: '#d5cdbb',
          300: '#b7af9c',
          400: '#a39b89',
          500: '#877f70',
          600: '#6b6457',
        },
        brass: {
          200: '#f0dcae',
          300: '#e3c286',
          400: '#d2a85f',
          500: '#b98f45',
          600: '#8e6b31',
          700: '#6a4f23',
        },
        verdigris: {
          300: '#a8cfbd',
          400: '#79b199',
          500: '#55907a',
          600: '#3d6b5b',
        },
        oxblood: {
          300: '#e3a89f',
          400: '#c4736a',
          500: '#a3554c',
          600: '#7c3d36',
        },
      },
      fontFamily: {
        sans: ['Archivo', 'Segoe UI', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      borderRadius: {
        none: '0',
        sm: '2px',
        DEFAULT: '2px',
        md: '3px',
        lg: '4px',
      },
      transitionTimingFunction: {
        out: 'cubic-bezier(0.23, 1, 0.32, 1)',
        'in-out': 'cubic-bezier(0.77, 0, 0.175, 1)',
        drawer: 'cubic-bezier(0.32, 0.72, 0, 1)',
      },
      maxWidth: {
        measure: '68ch',
      },
      keyframes: {
        strike: {
          from: { opacity: '0', transform: 'translateY(7px)', filter: 'blur(2px)' },
          to: { opacity: '1', transform: 'none', filter: 'blur(0)' },
        },
        stamp: {
          from: { opacity: '0', transform: 'scale(1.18) rotate(-3deg)', filter: 'blur(3px)' },
          to: { opacity: '1', transform: 'scale(1) rotate(-1.5deg)', filter: 'blur(0)' },
        },
        'rule-in': {
          from: { transform: 'scaleX(0)' },
          to: { transform: 'scaleX(1)' },
        },
        pulse: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.35' },
        },
        sweep: {
          from: { transform: 'translateX(-100%)' },
          to: { transform: 'translateX(100%)' },
        },
      },
      animation: {
        strike: 'strike 520ms cubic-bezier(0.23, 1, 0.32, 1) both',
        stamp: 'stamp 420ms cubic-bezier(0.2, 0.9, 0.3, 1.05) both',
        'rule-in': 'rule-in 620ms cubic-bezier(0.23, 1, 0.32, 1) both',
        pulse: 'pulse 2.4s ease-in-out infinite',
        sweep: 'sweep 1.6s cubic-bezier(0.23, 1, 0.32, 1) infinite',
      },
    },
  },
  plugins: [],
};
