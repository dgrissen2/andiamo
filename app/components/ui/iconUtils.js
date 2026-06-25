import React from 'react';

export function renderIcon(icon, props) {
  if (!icon) return null;
  if (React.isValidElement(icon)) {
    // Controls own icon color and size so every primitive stays visually consistent.
    return React.cloneElement(icon, props);
  }

  const Icon = icon;
  return <Icon {...props} />;
}
