#!/usr/bin/env python3
"""
Italian Lesson Generator

Generates B1 citizenship-exam Italian lessons with:
- Natural dialogues (2-3 speakers, ~1 minute)
- Progressive exercises (3 types, multiple questions each)
- Answer keys
- Uses interesting verbs from verbs_master.csv
- Focuses on B1 grammar, connectors, idiomatic expressions, and exam-ready comprehension

Usage:
    python generate_lessons.py --count 10 --topics "politics,travel,food,green_energy,work"
"""

import argparse
import csv
import json
import random
from pathlib import Path
from datetime import datetime
from openai import OpenAI
from dotenv import load_dotenv
import os

load_dotenv()

# Topics for B1 citizenship exam practice
DEFAULT_TOPICS = [
    "politics_and_voting",
    "italian_culture_and_history",
    "travel_and_tourism",
    "food_and_restaurants",
    "green_energy_and_environment",
    "work_and_careers",
    "daily_life_and_routines",
    "shopping_and_markets",
    "health_and_wellness",
    "technology_and_social_media"
]

# Exercise types
EXERCISE_TYPES = [
    "multiple_choice",
    "true_false",
    "fill_in_blank",
    "matching",
    "short_answer"
]


def load_verbs(csv_path):
    """Load interesting verbs from CSV."""
    verbs = []
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Skip non-verbs and very common ones
            if row['italian_word'] and row['italian_word'] not in ['essere', 'avere', 'fare', 'andare', 'venire']:
                verbs.append({
                    'italian': row['italian_word'],
                    'english': row['english_short_meaning'],
                    'auxiliary': row.get('auxiliary_verb', 'avere'),
                    'past_participle': row.get('past_participle', '')
                })
    return verbs


def generate_lesson(client, topic, verbs, lesson_number):
    """Generate a complete lesson using OpenAI."""
    
    # Select 8-12 interesting verbs for this lesson
    selected_verbs = random.sample(verbs, min(12, len(verbs)))
    verb_list = ", ".join([f"{v['italian']} ({v['english']})" for v in selected_verbs[:8]])
    
    prompt = f"""Create a B1 Italian citizenship-exam lesson on the topic: {topic}

REQUIREMENTS:
1. DIALOGUE (script.txt format):
   - 2-3 speakers with Italian names
   - ~20 lines total (~1 minute when spoken)
   - Natural conversation about {topic}
   - Use these verbs when possible: {verb_list}
   - Choose 2-4 natural targets from the B1 syllabus: articles with indefinites/demonstratives,
     indefinite adjectives/pronouns, comparatives/superlatives, simple and combined pronouns,
     ci/ne, relative pronouns che/cui/chi, governed prepositions, B1 adverbs, textual connectors,
     and idiomatic expressions
   - Verb targets may include deeper imperfetto uses, passato prossimo with agreement/irregular
     participles and adverbs between auxiliary and participle, futuro semplice/anterior,
     trapassato prossimo, condizionale presente, congiuntivo presente/imperfetto,
     congiuntivo esortativo, and aspectual verbs
   - Include common B1 connectors/discourse markers such as "anche", "inoltre", "in più",
     "invece", "però", "cioè", "per esempio", "infatti", "così", "allora", "perciò",
     "quindi", "dunque", and "insomma"
   - Include natural everyday idiomatic expressions suitable for a B1 exam taker
   - Include a few natural B1-exam red herrings: negated plans, corrected details,
     rejected alternatives, or near dates/times/places that sound plausible but are not the answer
   - Format: "Name: dialogue text" (one line per speaker turn)
   - Make it engaging, realistic, and useful for an intermediate Italian learner

If the topic is a very current event — elections, laws, public figures, technology releases,
local news, sports/news events, or anything phrased as "today", "latest", "recent", or
"current" — avoid unverified factual claims unless the user provides the details in the
prompt. Prefer a realistic generic scenario over inventing facts.

2. EXERCISES (3 different types, progressively harder):
   
   Exercise 1 (Easy - Comprehension):
   - Type: Multiple choice OR True/False
   - 5-6 questions about basic facts from the dialogue
   - Test listening comprehension
   - Use plausible distractors that reuse dialogue words but are wrong by one detail

   Exercise 2 (Medium - Vocabulary/Grammar):
   - Type: Fill in the blank OR Matching
   - 5-6 questions
   - Focus on key vocabulary and verb forms from dialogue
   
   Exercise 3 (Hard - Analysis):
   - Type: Multiple choice with tricky options OR Short answer
   - 4-5 questions
   - Require inference, understanding context, or subtle grammar distinctions
   - Include B1-style traps based on paraphrase, pronoun reference, negation, or corrected details
   - Prepare the learner for B1 exam-level comprehension

3. ANSWER KEY:
   - Complete answers for all exercises
   - Brief explanations for tricky questions

Return ONLY valid JSON in this exact format:
{{
  "dialogue": [
    {{"speaker": "Marco", "text": "Buongiorno!"}},
    {{"speaker": "Giulia", "text": "Ciao Marco, come stai?"}}
  ],
  "exercises": {{
    "exercise1": {{
      "title": "Comprensione",
      "type": "multiple_choice",
      "questions": [
        {{
          "question": "Question text?",
          "options": ["A) option1", "B) option2", "C) option3", "D) option4"],
          "answer": "B"
        }}
      ]
    }},
    "exercise2": {{
      "title": "Vocabolario e Grammatica",
      "type": "fill_in_blank",
      "questions": [
        {{
          "question": "Marco _____ (andare) al mercato ieri.",
          "answer": "è andato"
        }}
      ]
    }},
    "exercise3": {{
      "title": "Analisi",
      "type": "multiple_choice",
      "questions": [...]
    }}
  }},
  "answers": {{
    "exercise1": ["B", "A", "C", "D", "B"],
    "exercise2": ["è andato", "comprava", "ha detto"],
    "exercise3": ["C", "A", "B", "D"]
  }},
  "explanations": {{
    "exercise3_q1": "Explanation for tricky question..."
  }}
}}"""

    response = client.responses.create(
        model="gpt-4o",
        instructions=(
            "You are an expert Italian language teacher creating B1 citizenship-exam "
            "lessons. Always return valid JSON."
        ),
        input=prompt,
        temperature=0.8,
        text={"format": {"type": "json_object"}},
    )
    
    return json.loads(response.output_text)


def save_lesson(lesson_data, topic, lesson_number, output_dir):
    """Save lesson to folder structure."""
    
    # Create lesson folder
    date_str = datetime.now().strftime("%Y-%m-%d")
    lesson_name = f"{date_str}_{topic.replace('_', '-')}-{lesson_number:02d}"
    lesson_dir = output_dir / lesson_name / 'input'
    lesson_dir.mkdir(parents=True, exist_ok=True)
    
    # Save script.txt
    script_path = lesson_dir / 'script.txt'
    with open(script_path, 'w', encoding='utf-8') as f:
        for line in lesson_data['dialogue']:
            f.write(f"{line['speaker']}: {line['text']}\n")
    
    # Save exercises.md
    exercises_path = lesson_dir / 'exercises.md'
    with open(exercises_path, 'w', encoding='utf-8') as f:
        f.write(f"# Esercizi - Lezione: {topic.replace('_', ' ').title()}\n\n")
        
        for ex_num, (ex_key, ex_data) in enumerate(lesson_data['exercises'].items(), 1):
            f.write(f"## Esercizio {ex_num}: {ex_data['title']}\n\n")
            
            for q_num, q in enumerate(ex_data['questions'], 1):
                f.write(f"{q_num}. {q['question']}\n")
                if 'options' in q:
                    for opt in q['options']:
                        f.write(f"   {opt}\n")
                f.write("\n")
    
    # Save answers.md
    answers_path = lesson_dir / 'answers.md'
    with open(answers_path, 'w', encoding='utf-8') as f:
        f.write(f"# Risposte - Lezione: {topic.replace('_', ' ').title()}\n\n")
        
        for ex_num, (ex_key, answers) in enumerate(lesson_data['answers'].items(), 1):
            ex_title = lesson_data['exercises'][ex_key]['title']
            f.write(f"## Esercizio {ex_num}: {ex_title}\n\n")
            
            for q_num, answer in enumerate(answers, 1):
                f.write(f"{q_num}. {answer}\n")
                
                # Add explanation if exists
                exp_key = f"{ex_key}_q{q_num}"
                if exp_key in lesson_data.get('explanations', {}):
                    f.write(f"   *{lesson_data['explanations'][exp_key]}*\n")
            f.write("\n")
    
    return lesson_dir.parent


def main():
    parser = argparse.ArgumentParser(description='Generate Italian B1 lessons')
    parser.add_argument('--count', type=int, default=10, help='Number of lessons to generate')
    parser.add_argument('--topics', type=str, help='Comma-separated topics (optional)')
    parser.add_argument('--verbs-csv', type=Path, 
                       default=Path('course/anki_flashcards/verbs_master.csv'),
                       help='Path to verbs CSV')
    parser.add_argument('--output', type=Path, default=Path('lessons'),
                       help='Output directory')
    
    args = parser.parse_args()
    
    # Load OpenAI client
    api_key = os.getenv('OPENAI_API_KEY')
    if not api_key:
        print("Error: OPENAI_API_KEY not found")
        return 1
    
    client = OpenAI(api_key=api_key)
    
    # Load verbs
    print(f"📚 Loading verbs from {args.verbs_csv}...")
    verbs = load_verbs(args.verbs_csv)
    print(f"   Found {len(verbs)} verbs")
    
    # Determine topics
    if args.topics:
        topics = args.topics.split(',')
    else:
        topics = random.sample(DEFAULT_TOPICS, args.count)
    
    print(f"\n🎯 Generating {args.count} lessons...")
    print(f"   Topics: {', '.join(topics)}\n")
    
    generated_lessons = []
    
    for i, topic in enumerate(topics[:args.count], 1):
        print(f"[{i}/{args.count}] Generating: {topic}...")
        
        try:
            lesson_data = generate_lesson(client, topic, verbs, i)
            lesson_dir = save_lesson(lesson_data, topic, i, args.output)
            generated_lessons.append(lesson_dir)
            print(f"   ✓ Saved to: {lesson_dir}")
        
        except Exception as e:
            print(f"   ✗ Error: {e}")
            continue
    
    print(f"\n✅ Generated {len(generated_lessons)} lessons!")
    print(f"\nTo generate audio for all lessons, run:")
    print(f"for dir in {args.output}/*/input; do")
    print(f"  python make_listening_bundle.py \"$dir\" --provider elevenlabs --speed 0.75")
    print(f"done")
    
    return 0


if __name__ == '__main__':
    exit(main())
