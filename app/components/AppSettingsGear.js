import React from 'react';
import { Settings } from 'lucide-react-native';
import { useReviewSettings } from '../contexts/ReviewSettingsContext';
import { IconButton } from './ui';

export default function AppSettingsGear() {
  const { openSettings } = useReviewSettings();

  return (
    <IconButton
      accessibilityLabel="Open settings"
      icon={Settings}
      onPress={openSettings}
      size="sm"
      variant="soft"
    />
  );
}
