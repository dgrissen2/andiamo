#!/usr/bin/env python3
"""
Generate 4 sets of Anki flashcards from verbs_master.csv for Dec 17.

This script creates:
1. Dec 17 irregular present tense verbs (filtered by irregular_present=TRUE)
2. Dec 17 all verbs (basic vocabulary)
3. Dec 17 passato prossimo (all verbs with past tense info)
4. Dec 17 image verbs (all verbs with image URLs)
"""

import csv
import os
from pathlib import Path
from typing import List, Dict, Any, Optional


def load_verbs_csv(csv_path: str) -> List[Dict[str, Any]]:
    """
    Load verbs from the master CSV file.
    
    Args:
        csv_path: Path to the verbs_master.csv file
        
    Returns:
        List of dictionaries containing verb data
    """
    verbs = []
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            verbs.append(row)
    return verbs


def clean_value(value: Optional[str]) -> str:
    """
    Clean CSV values, replacing None/empty with empty string.
    
    Args:
        value: Value to clean
        
    Returns:
        Cleaned string value
    """
    if value is None:
        return ""
    return str(value).strip()


def generate_irregular_present_verbs(verbs: List[Dict[str, Any]], output_path: str) -> None:
    """
    Generate CSV for irregular present tense verbs.
    
    Format:
    - Front: italian_word
    - Back: english_short_meaning
    - Phonetic: phonetic_pronunciation
    - Example: present_irregular_conjugation
    
    Args:
        verbs: List of verb dictionaries
        output_path: Path to output CSV file
    """
    # Filter verbs where irregular_present is TRUE
    irregular_verbs = [
        v for v in verbs 
        if clean_value(v.get('irregular_present', '')).upper() == 'TRUE'
    ]
    
    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        # Write header
        writer.writerow(['italian', 'english', 'phonetic', 'Example'])
        
        # Write data rows
        for verb in irregular_verbs:
            italian = clean_value(verb.get('italian_word', ''))
            english = clean_value(verb.get('english_short_meaning', ''))
            phonetic = clean_value(verb.get('phonetic_pronunciation', ''))
            example = clean_value(verb.get('present_irregular_conjugation', ''))
            
            # Skip rows with empty Italian word
            if italian:
                writer.writerow([italian, english, phonetic, example])


def generate_all_verbs(verbs: List[Dict[str, Any]], output_path: str) -> None:
    """
    Generate CSV for all verbs (basic vocabulary).
    
    Format:
    - Front: italian_word
    - Back: english_short_meaning
    - Phonetic: phonetic_pronunciation
    - Example: english_long_meaning
    
    Args:
        verbs: List of verb dictionaries
        output_path: Path to output CSV file
    """
    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        # Write header
        writer.writerow(['italian', 'english', 'phonetic', 'Example'])
        
        # Write data rows
        for verb in verbs:
            italian = clean_value(verb.get('italian_word', ''))
            english = clean_value(verb.get('english_short_meaning', ''))
            phonetic = clean_value(verb.get('phonetic_pronunciation', ''))
            example = clean_value(verb.get('english_long_meaning', ''))
            
            # Skip rows with empty Italian word
            if italian:
                writer.writerow([italian, english, phonetic, example])


def generate_passato_prossimo(verbs: List[Dict[str, Any]], output_path: str) -> None:
    """
    Generate CSV for passato prossimo flashcards.
    
    Format:
    - Front: italian_word
    - Back: english_short_meaning
    - Example: auxiliary_verb | past_participle
    - Phonetic: phonetic_pronunciation
    - Context: example_passato_prossimo
    
    Args:
        verbs: List of verb dictionaries
        output_path: Path to output CSV file
    """
    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        # Write header
        writer.writerow(['italian', 'english', 'Example', 'phonetic', 'Context'])
        
        # Write data rows
        for verb in verbs:
            italian = clean_value(verb.get('italian_word', ''))
            english = clean_value(verb.get('english_short_meaning', ''))
            auxiliary = clean_value(verb.get('auxiliary_verb', ''))
            past_part = clean_value(verb.get('past_participle', ''))
            phonetic = clean_value(verb.get('phonetic_pronunciation', ''))
            context = clean_value(verb.get('example_passato_prossimo', ''))
            
            # Combine auxiliary and past participle with pipe separator
            example = f"{auxiliary} | {past_part}".strip(' |')
            
            # Skip rows with empty Italian word
            if italian:
                writer.writerow([italian, english, example, phonetic, context])


def generate_image_verbs(verbs: List[Dict[str, Any]], output_path: str) -> None:
    """
    Generate CSV for image-based flashcards.
    
    Format:
    - img_url: image URL
    - italian: Italian word
    - english: English short meaning
    - phonetic: Phonetic pronunciation
    
    Args:
        verbs: List of verb dictionaries
        output_path: Path to output CSV file
    """
    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        # Write header
        writer.writerow(['img_url', 'italian', 'english', 'phonetic'])
        
        # Write data rows
        for verb in verbs:
            image_url = clean_value(verb.get('image_url', ''))
            italian = clean_value(verb.get('italian_word', ''))
            english = clean_value(verb.get('english_short_meaning', ''))
            phonetic = clean_value(verb.get('phonetic_pronunciation', ''))
            
            # Only include rows with both image URL and Italian word
            if image_url and italian:
                writer.writerow([image_url, italian, english, phonetic])


def main() -> None:
    """
    Main function to generate all 4 flashcard sets.
    """
    # Set up paths
    script_dir = Path(__file__).parent
    csv_path = script_dir / 'course' / 'anki_flashcards' / 'verbs_master.csv'
    output_dir = script_dir / 'course' / 'anki_flashcards'
    
    # Verify input file exists
    if not csv_path.exists():
        print(f"Error: Input file not found: {csv_path}")
        return
    
    # Load verbs data
    print(f"Loading verbs from {csv_path}...")
    verbs = load_verbs_csv(str(csv_path))
    print(f"Loaded {len(verbs)} verbs")
    
    # Generate each flashcard set
    print("\nGenerating flashcard sets...")
    
    # 1. Irregular present tense verbs
    output1 = output_dir / 'Dec 17 irregular present tense verbs.csv'
    print(f"1. Generating irregular present tense verbs -> {output1.name}")
    generate_irregular_present_verbs(verbs, str(output1))
    
    # 2. All verbs - SKIPPED per user request
    # output2 = output_dir / 'Dec 17 all verbs.csv'
    # print(f"2. Generating all verbs -> {output2.name}")
    # generate_all_verbs(verbs, str(output2))
    
    # 3. Passato prossimo
    output3 = output_dir / 'Dec 17 passato prossimo.csv'
    print(f"3. Generating passato prossimo -> {output3.name}")
    generate_passato_prossimo(verbs, str(output3))
    
    # 4. Image verbs
    output4 = output_dir / 'Dec 17 image verbs.csv'
    print(f"4. Generating image verbs -> {output4.name}")
    generate_image_verbs(verbs, str(output4))
    
    print("\nAll flashcard sets generated successfully!")


if __name__ == '__main__':
    main()

