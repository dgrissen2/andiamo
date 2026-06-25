import { StyleSheet } from 'react-native';
import { colors, radii, spacing, typography } from '../../theme/tokens';

export const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
  },
  header: {
    alignItems: 'center',
    backgroundColor: colors.background,
    flexDirection: 'row',
    paddingHorizontal: spacing[5],
    paddingTop: spacing[4],
    paddingBottom: spacing[3],
  },
  title: {
    color: colors.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.bold,
    marginLeft: spacing[3],
  },
  tabs: {
    marginHorizontal: spacing[5],
    marginBottom: spacing[3],
  },
  audioView: {
    flex: 1,
    paddingBottom: spacing[6],
    paddingHorizontal: spacing[5],
    paddingTop: spacing[3],
  },
  subtitleContainer: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    marginBottom: spacing[5],
  },
  subtitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['2xl'],
    lineHeight: Math.round(typography.size['2xl'] * typography.lineHeight.relaxed),
    textAlign: 'center',
  },
  subtitleError: {
    fontSize: 18,
    textAlign: 'center',
    color: '#B00020',
    lineHeight: 28,
    fontWeight: '600',
  },
  progressContainer: {
    alignItems: 'center',
    flexDirection: 'row',
    marginBottom: spacing[5],
  },
  timeText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    textAlign: 'center',
    width: 50,
  },
  progressBar: {
    backgroundColor: colors.borderSubtle,
    borderRadius: 2,
    flex: 1,
    height: 4,
    marginHorizontal: spacing[3],
    position: 'relative',
  },
  progressFill: {
    backgroundColor: colors.accent,
    borderRadius: 2,
    height: '100%',
  },
  progressHandle: {
    backgroundColor: colors.accent,
    borderRadius: 8,
    height: 16,
    marginLeft: -8,
    position: 'absolute',
    top: -6,
    width: 16,
  },
  controls: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'center',
    marginBottom: spacing[5],
  },
  controlButton: {
    marginHorizontal: spacing[2],
  },
  playControlButton: {
    marginHorizontal: spacing[3],
  },
  speedControls: {
    alignItems: 'center',
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
  },
  speedLabel: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    marginRight: spacing[3],
  },
  speedChip: {
    marginBottom: spacing[2],
    marginRight: spacing[2],
  },
  disabledControl: {
    opacity: 0.45,
  },
  exercisesKeyboardAvoider: {
    flex: 1,
  },
  exercisesView: {
    flex: 1,
    paddingBottom: spacing[6],
    paddingHorizontal: spacing[5],
    paddingTop: spacing[3],
  },
  exercisesContent: {
    paddingBottom: 32,
  },
  exercise: {
    marginBottom: spacing[5],
  },
  exerciseTitle: {
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.bold,
    marginBottom: spacing[4],
  },
  quizErrorText: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    marginBottom: spacing[4],
  },
  question: {
    marginBottom: spacing[5],
  },
  questionText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    marginBottom: spacing[3],
  },
  hintBlock: {
    alignItems: 'flex-start',
    marginBottom: spacing[3],
    marginTop: -spacing[2],
  },
  hintToggle: {
    minHeight: 32,
    paddingHorizontal: spacing[2],
  },
  questionHint: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    marginTop: spacing[1],
  },
  options: {
    marginTop: spacing[1],
  },
  option: {
    backgroundColor: colors.accentSoft,
    borderColor: 'transparent',
    borderRadius: radii.md,
    borderWidth: 1,
    marginBottom: spacing[2],
    padding: spacing[4],
  },
  selectedOption: {
    backgroundColor: colors.overlay,
    borderColor: colors.accent,
  },
  correctOption: {
    backgroundColor: colors.successSoft,
    borderColor: colors.success,
  },
  wrongOption: {
    backgroundColor: colors.dangerSoft,
    borderColor: colors.danger,
  },
  optionText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
  },
  textInput: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    padding: spacing[4],
  },
  reorderChipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    gap: spacing[3],
    marginBottom: spacing[5],
  },
  reorderChip: {
    backgroundColor: colors.infoSoft,
    borderColor: colors.borderSubtle,
    borderWidth: 1,
    borderRadius: radii.md,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  reorderChipDisabled: {
    opacity: 0.5,
  },
  reorderChipText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.semibold,
  },
  reorderInput: {
    marginTop: 2,
  },
  reorderFallbackText: {
    color: '#666',
    fontSize: 14,
    fontStyle: 'italic',
    marginBottom: 10,
    textAlign: 'center',
  },
  correctInput: {
    backgroundColor: colors.successSoft,
    borderColor: colors.success,
  },
  wrongInput: {
    backgroundColor: colors.dangerSoft,
    borderColor: colors.danger,
  },
  feedback: {
    marginTop: spacing[2],
  },
  correctText: {
    color: colors.success,
    fontFamily: typography.fontFamily.sans,
    fontWeight: typography.weight.semibold,
  },
  wrongText: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontWeight: typography.weight.semibold,
  },
  exerciseButtons: {
    marginVertical: spacing[6],
  },
  translateFloating: {
    alignSelf: 'center',
    marginTop: spacing[3],
  },
  accessory: {
    backgroundColor: '#F8F8F8',
    borderTopWidth: 1,
    borderTopColor: '#DDD',
    paddingHorizontal: 12,
    paddingVertical: 8,
    alignItems: 'flex-end',
  },
  accessoryButton: {
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  accessoryText: {
    color: '#2196F3',
    fontSize: 16,
    fontWeight: '700',
  },
});
