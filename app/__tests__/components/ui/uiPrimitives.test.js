import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text, TextInput } from 'react-native';
import { Search } from 'lucide-react-native';
import {
  Button,
  Card,
  Chip,
  EmptyState,
  IconButton,
  SectionHeader,
  SegmentedControl,
  TextField,
} from '../../../components/ui';
import tokens, { colors, spacing } from '../../../theme/tokens';

describe('Andiamo UI primitives', () => {
  test('exports usable token groups', () => {
    expect(tokens.colors.text).toBe(colors.text);
    expect(spacing[5]).toBe(16);
  });

  test('renders core primitive controls without throwing', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <Card>
          <SectionHeader eyebrow="RIPASSO" title="Review" subtitle="3 words due" />
          <Button title="Continue" iconLeft={Search} />
          <IconButton icon={Search} accessibilityLabel="Search" />
          <Chip label="B1 core" selected />
          <TextField label="Italian word" value="andiamo" onChangeText={() => {}} />
          <SegmentedControl
            value="lessons"
            onChange={() => {}}
            options={[
              { value: 'lessons', label: 'Lessons' },
              { value: 'review', label: 'Review', badge: '3' },
            ]}
          />
          <EmptyState title="Nothing due" message="You are clear for now." />
        </Card>
      );
    });

    const texts = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(texts).toContain('Continue');
    expect(texts).toContain('B1 core');
    expect(texts).toContain('Nothing due');
    expect(tree.root.findAllByType(TextInput)).toHaveLength(1);
  });

  test('button exposes disabled and busy accessibility states while loading', () => {
    let tree;
    act(() => {
      tree = renderer.create(<Button title="Save" loading accessibilityState={{ expanded: true }} />);
    });

    const pressable = tree.root.find(
      (node) => node.props.accessibilityState?.busy === true
    );
    expect(pressable.props.accessibilityState).toMatchObject({
      disabled: true,
      busy: true,
      expanded: true,
    });
  });

  test('loading button falls back to a useful accessibility label', () => {
    let tree;
    act(() => {
      tree = renderer.create(<Button loading />);
    });

    const pressable = tree.root.find(
      (node) => node.props.accessibilityLabel === 'Loading'
    );
    expect(pressable.props.accessibilityState).toMatchObject({
      disabled: true,
      busy: true,
    });
  });

  test('button requires visible content outside loading state', () => {
    // React 19's test renderer defers render-time errors; call directly to test the guard.
    expect(() => Button({})).toThrow('Button requires title or children.');
    expect(() => Button({ title: '' })).toThrow('Button requires title or children.');
    expect(() => Button({ children: <Text>Go</Text> })).toThrow(
      'Button title or children must be text.'
    );
  });

  test('icon button requires a label and preserves disabled state', () => {
    expect(() => IconButton({ icon: Search })).toThrow(
      'IconButton requires accessibilityLabel.'
    );

    let tree;
    act(() => {
      tree = renderer.create(
        <IconButton
          icon={Search}
          accessibilityLabel="Search"
          accessibilityState={{ expanded: true }}
          disabled
        />
      );
    });

    const pressable = tree.root.find(
      (node) => node.props.accessibilityRole === 'button'
        && node.props.accessibilityLabel === 'Search'
    );
    expect(pressable.props.accessibilityState).toMatchObject({
      disabled: true,
      expanded: true,
    });
  });

  test('chip requires visible content', () => {
    expect(() => Chip({})).toThrow('Chip requires label or children.');
    expect(() => Chip({ label: '' })).toThrow('Chip requires label or children.');
  });

  test('static selected chip exposes selected accessibility state', () => {
    let tree;
    act(() => {
      tree = renderer.create(<Chip label="B1 core" selected />);
    });

    const chip = tree.root.find(
      (node) => node.props.accessibilityRole === 'text'
        && node.props.accessibilityLabel === 'B1 core'
    );
    expect(chip.props.accessibilityState).toMatchObject({ selected: true });
  });

  test('segmented control hides empty and zero badges', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <SegmentedControl
          value="today"
          onChange={() => {}}
          options={[
            { value: 'today', label: 'Today', badge: 0 },
            { value: 'week', label: 'Week', badge: '' },
            { value: 'blank', label: 'Blank', badge: '   ' },
            { value: 'due', label: 'Due', badge: 2 },
          ]}
        />
      );
    });

    const texts = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(texts).not.toContain(0);
    expect(texts).not.toContain('');
    expect(texts).not.toContain('   ');
    expect(texts).toContain(2);
  });

  test('segmented control keeps inactive light icons readable', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <SegmentedControl
          value="lessons"
          onChange={() => {}}
          options={[
            { value: 'lessons', label: 'Lessons', icon: Search },
            { value: 'review', label: 'Review', icon: Search },
          ]}
        />
      );
    });

    const icons = tree.root.findAllByType(Search);
    expect(icons[0].props.color).toBe(colors.text);
    expect(icons[1].props.color).toBe(colors.accent);
  });

  test('text field preserves controlled accessibility and placeholder props', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <TextField
          label="Italian word"
          error="Required"
          accessibilityHint="Caller hint"
          placeholderTextColor={colors.danger}
          value=""
          onChangeText={() => {}}
        />
      );
    });

    const input = tree.root.findByType(TextInput);
    expect(input.props.accessibilityHint).toBe('Required');
    expect(input.props.accessibilityLabel).toBe('Italian word');
    expect(input.props.placeholderTextColor).toBe(colors.danger);
  });

  test('text field preserves caller accessibility hint when no hint or error is set', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <TextField
          label="Italian word"
          accessibilityHint="Caller hint"
          value=""
          onChangeText={() => {}}
        />
      );
    });

    const input = tree.root.findByType(TextInput);
    expect(input.props.accessibilityHint).toBe('Caller hint');
  });

  test('button icon styling overrides element defaults', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <Button
          title="Search"
          iconLeft={<Search color="red" size={99} />}
        />
      );
    });

    const icon = tree.root.findByType(Search);
    expect(icon.props.color).toBe(colors.textInverse);
    expect(icon.props.size).toBe(18);
  });

  test('button accepts explicit icon color for themed surfaces', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <Button
          title="Search"
          iconLeft={Search}
          iconColor={colors.timer.text}
        />
      );
    });

    const icon = tree.root.findByType(Search);
    expect(icon.props.color).toBe(colors.timer.text);
  });
});
