import { Platform } from 'react-native';

export const palette = {
  ink: '#1F3A5F',
  ink900: '#142744',
  ink700: '#2E4A73',
  mare: '#3E5E95',
  mare600: '#4F6FA8',
  mare500: '#6B85B8',
  nebbia700: '#6A7498',
  nebbia500: '#8A94B8',
  nebbia300: '#B8BFD4',
  nebbia200: '#D0D5E2',
  nebbia100: '#E5E8EF',
  nebbia50: '#F0F2F7',
  coralla: '#D4647A',
  coralla600: '#C04E66',
  coralla100: '#FAE6EB',
  viola: '#7A6BA8',
  viola600: '#6556A0',
  viola100: '#EDE9F3',
  paper: '#F4F2EE',
  latte: '#FAF8F4',
  panna: '#FFFDF9',
  inchiostro: '#0F1B2D',
  warning: '#C8893B',
  warningSoft: '#F7E7D1',
  danger: '#B84444',
  danger700: '#963737',
  dangerSoft: '#F6DEDE',
  white: '#FFFFFF',
};

export const colors = {
  background: palette.paper,
  scrim: 'rgba(15, 27, 45, 0.48)',
  surface: palette.latte,
  overlay: palette.panna,
  inverse: palette.ink,
  text: palette.ink,
  textMuted: palette.nebbia700,
  textSubtle: palette.nebbia500,
  textInverse: palette.panna,
  textInverseMuted: 'rgba(255, 253, 249, 0.72)',
  border: palette.nebbia200,
  borderSubtle: palette.nebbia100,
  borderStrong: palette.nebbia300,
  accent: palette.mare,
  accentHover: palette.mare600,
  accentSoft: palette.nebbia50,
  success: palette.coralla,
  successSoft: palette.coralla100,
  warning: palette.warning,
  warningSoft: palette.warningSoft,
  danger: palette.danger,
  dangerPressed: palette.danger700,
  dangerSoft: palette.dangerSoft,
  info: palette.viola,
  infoSoft: palette.viola100,
  timer: {
    background: palette.inchiostro,
    surface: '#17263D',
    surfaceElevated: '#203452',
    text: palette.panna,
    textMuted: '#B8C2DA',
    border: 'rgba(250, 248, 244, 0.14)',
    accent: palette.coralla,
    shortBreak: '#6AC7BA',
    longBreak: palette.mare500,
  },
};

export const spacing = {
  0: 0,
  1: 2,
  2: 4,
  3: 8,
  4: 12,
  5: 16,
  6: 20,
  7: 24,
  8: 32,
  9: 40,
  10: 56,
  11: 80,
};

export const radii = {
  xs: 4,
  sm: 6,
  md: 10,
  lg: 14,
  xl: 20,
  full: 999,
};

export const typography = {
  fontFamily: {
    sans: Platform.select({ ios: 'System', android: 'sans-serif', default: 'System' }),
    serif: Platform.select({ ios: 'Georgia', android: 'serif', default: 'Georgia' }),
    mono: Platform.select({ ios: 'Menlo', android: 'monospace', default: 'monospace' }),
  },
  size: {
    xs: 11,
    sm: 13,
    base: 14,
    md: 15,
    lg: 17,
    xl: 20,
    '2xl': 24,
    '3xl': 30,
    '4xl': 38,
  },
  lineHeight: {
    tight: 1.2,
    snug: 1.35,
    normal: 1.5,
    relaxed: 1.65,
  },
  weight: {
    regular: '400',
    medium: '500',
    semibold: '600',
    bold: '700',
  },
  tracking: {
    normal: 0,
    wide: 0.4,
    wider: 0.8,
  },
};

function iosShadow(y, radius, opacity) {
  return {
    shadowColor: palette.ink,
    shadowOffset: { width: 0, height: y },
    shadowOpacity: opacity,
    shadowRadius: radius,
  };
}

export const shadows = {
  none: {},
  xs: Platform.select({
    ios: iosShadow(1, 2, 0.04),
    android: { elevation: 1 },
    default: {},
  }),
  sm: Platform.select({
    ios: iosShadow(2, 6, 0.06),
    android: { elevation: 2 },
    default: {},
  }),
  md: Platform.select({
    ios: iosShadow(8, 20, 0.08),
    android: { elevation: 4 },
    default: {},
  }),
  lg: Platform.select({
    ios: iosShadow(20, 40, 0.12),
    android: { elevation: 8 },
    default: {},
  }),
};

export const touch = {
  minTarget: 44,
  hitSlop: { top: 8, right: 8, bottom: 8, left: 8 },
};

export const motion = {
  duration: {
    micro: 120,
    short: 220,
    medium: 320,
    long: 400,
  },
};

const tokens = {
  palette,
  colors,
  spacing,
  radii,
  typography,
  shadows,
  touch,
  motion,
};

export default tokens;
