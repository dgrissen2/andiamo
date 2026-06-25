/**
 * Parse exercises from markdown format
 */

export function parseExercises(exercisesMarkdown, answersMarkdown) {
    const exercises = [];

    // Try standard format first (## Esercizio 1:, ## Esercizio 2:, etc.)
    let exerciseSections = exercisesMarkdown.split(/## Esercizio \d+:/);
    let answerSections = answersMarkdown.split(/## Esercizio \d+:/);

    // If standard format didn't work, try alternative format (## Comprensione, ## Vocabolario, etc.)
    if (exerciseSections.length <= 1) {
        exerciseSections = exercisesMarkdown.split(/## /);
        answerSections = answersMarkdown.split(/## /);
    }

    for (let i = 1; i < exerciseSections.length; i++) {
        const exerciseText = exerciseSections[i];
        const answerText = answerSections[i] || '';

        // Extract title from first line if it exists
        const lines = exerciseText.trim().split('\n');
        const title = lines[0] ? lines[0].trim() : `Esercizio ${i}`;

        const questions = parseQuestions(exerciseText, answerText);

        if (questions.length > 0) {
            exercises.push({
                title: title.replace(/\*\*/g, ''), // Remove markdown bold
                questions
            });
        }
    }

    return exercises;
}

function parseQuestions(exerciseText, answerText) {
    const questions = [];
    const lines = exerciseText.trim().split('\n');
    const answerLines = answerText.trim().split('\n');

    let currentQuestion = null;
    let questionNumber = 0;

    for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;

        // Check if it's a question number (starts with digit followed by period)
        const questionMatch = trimmed.match(/^(\d+)\.\s+(.+)/);
        if (questionMatch) {
            if (currentQuestion) {
                questions.push(currentQuestion);
            }

            questionNumber = parseInt(questionMatch[1]);
            const questionText = questionMatch[2];
            const reorderText = extractReorderText(questionText);
            const questionType = reorderText
                ? 'reorder'
                : questionText.includes('_____') ? 'fill-blank' : 'multiple-choice';

            // Get answer for this question
            const answer = getAnswer(answerLines, questionNumber);

            currentQuestion = {
                number: questionNumber,
                text: reorderText || questionText,
                options: [],
                answer: answer,
                hint: null,
                type: questionType
            };
        } else if (currentQuestion && trimmed.match(/^(Hint|Suggerimento):\s+/i)) {
            currentQuestion.hint = trimmed.replace(/^(Hint|Suggerimento):\s+/i, '').trim();
        } else if (currentQuestion && trimmed.match(/^[A-D]\)/)) {
            // It's a multiple choice option
            currentQuestion.options.push(trimmed);
        } else if (currentQuestion && trimmed.includes('_____')) {
            // It's a fill-in-the-blank question
            currentQuestion.type = 'fill-blank';
            currentQuestion.text = trimmed;
        } else if (currentQuestion && trimmed.includes(' / ') && !trimmed.match(/^[A-D]\)/)) {
            // It's a sentence reordering question (words separated by " / ")
            currentQuestion.type = 'reorder';
            currentQuestion.text = extractReorderText(trimmed) || trimmed;
        }
    }

    if (currentQuestion) {
        questions.push(currentQuestion);
    }

    return questions;
}

function extractReorderText(text) {
    const rawText = String(text || '').trim();
    if (!rawText.includes(' / ')) return '';

    const instructionPattern = /^(riordina(?:\s+la\s+frase)?|metti\s+le\s+parole\s+in\s+ordine|tap\s+the\s+words\s+in\s+order)\s*:?\s*/i;
    const withoutInstruction = rawText.replace(instructionPattern, '').trim();
    if (withoutInstruction !== rawText && withoutInstruction.includes(' / ')) {
        return withoutInstruction;
    }

    const colonIndex = rawText.indexOf(':');
    if (colonIndex >= 0) {
        const beforeColon = rawText.slice(0, colonIndex);
        const afterColon = rawText.slice(colonIndex + 1).trim();
        if (!beforeColon.includes(' / ') && afterColon.includes(' / ')) {
            return afterColon;
        }
    }

    return rawText;
}

function getAnswer(answerLines, questionNumber) {
    for (const line of answerLines) {
        const trimmed = line.trim();
        const match = trimmed.match(new RegExp(`^${questionNumber}\\.\\s+(.+)`));
        if (match) {
            return match[1].trim();
        }
    }
    return '';
}

// ─── Production drill types (§18) ───

const PRODUCTION_DRILL_TYPES = [
  "anchor_recall",
  "cloze",
  "paraphrase",
  "variation",
  "guided_cluster_production",
  "scenario_production",
  "rescue_rearrange",
];

export function parseProductionDrill(raw) {
  if (!raw || !raw.type) return null;

  const type = raw.type;
  if (!PRODUCTION_DRILL_TYPES.includes(type)) return null;

  const drill = {
    type,
    key: raw.key || null,
    prompt: raw.prompt || null,
    target: raw.target || null,
    difficulty: raw.difficulty || "medium",
  };

  if (type === "anchor_recall") {
    drill.translation = raw.translation || null;
    drill.anchor_sentence = raw.anchor_sentence || null;
  }

  if (type === "cloze") {
    drill.sentence = raw.sentence || null;
    drill.target_word = raw.target_word || null;
    if (raw.subtype === "fast_phrase") {
      drill.subtype = "fast_phrase";
      drill.target_phrase = raw.target_phrase || null;
    }
  }

  if (type === "paraphrase" || type === "variation") {
    drill.source_sentence = raw.source_sentence || null;
  }

  if (type === "guided_cluster_production") {
    drill.cluster_id = raw.cluster_id || null;
    drill.words = raw.words || [];
  }

  if (type === "scenario_production") {
    drill.scenario = raw.scenario || null;
    drill.role = raw.role || null;
  }

  if (type === "rescue_rearrange") {
    drill.fragments = raw.fragments || [];
    drill.correct_order = raw.correct_order || [];
  }

  return drill;
}

export function isValidDrillType(type) {
  return PRODUCTION_DRILL_TYPES.includes(type);
}

export { PRODUCTION_DRILL_TYPES };

export function checkAnswer(question, userAnswer) {
    const correctAnswer = question.answer.toLowerCase().trim();
    const userAnswerClean = userAnswer.toLowerCase().trim();

    if (!userAnswerClean) return false;

    if (question.type === 'reorder') {
        // For reorder, compare normalized sentences (ignore case, punctuation, extra spaces)
        const normalize = (s) => s.toLowerCase().replace(/[.,!?;:'"]/g, '').replace(/\s+/g, ' ').trim();
        return normalize(correctAnswer) === normalize(userAnswerClean);
    } else if (question.type === 'fill-blank') {
        // For fill-in-the-blank, check exact match or common variations
        // Remove parentheses and extra info from correct answer
        const cleanCorrect = correctAnswer.replace(/\(.*?\)/g, '').trim();

        // Check exact match
        if (cleanCorrect === userAnswerClean) return true;

        // Check if user answer matches any word in the correct answer (for multi-word answers)
        const correctWords = cleanCorrect.split(/\s+/);
        const userWords = userAnswerClean.split(/\s+/);

        // If it's a single word answer, require exact match
        if (correctWords.length === 1) {
            return correctWords[0] === userAnswerClean;
        }

        // For multi-word, check if all user words are in correct answer
        return userWords.every(word => correctWords.includes(word));
    } else {
        // For multiple choice, just check the letter (A, B, C, D)
        const correctLetter = correctAnswer.charAt(0).toUpperCase();
        const userLetter = userAnswerClean.charAt(0).toUpperCase();
        return correctLetter === userLetter;
    }
}
