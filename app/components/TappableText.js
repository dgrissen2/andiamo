import React from 'react';
import { StyleSheet, Text } from 'react-native';
import { colors, radii } from '../theme/tokens';

export default function TappableText({ text, style, selectedIndices = [], onWordPress }) {
  if (!text || !onWordPress) {
    return <Text style={style}>{text}</Text>;
  }

  const words = text.split(/(\s+)/);
  let wordIndex = 0;

  return (
    <Text style={style}>
      {words.map((segment, i) => {
        if (/^\s+$/.test(segment)) {
          return segment;
        }
        const idx = wordIndex++;
        const isSelected = selectedIndices.includes(idx);
        return (
          <Text
            key={i}
            onPress={() => onWordPress(idx)}
            style={isSelected ? styles.selectedWord : undefined}
          >
            {segment}
          </Text>
        );
      })}
    </Text>
  );
}

const styles = StyleSheet.create({
  selectedWord: {
    backgroundColor: colors.infoSoft,
    borderRadius: radii.xs,
  },
});
