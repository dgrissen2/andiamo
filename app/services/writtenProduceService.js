import { getSrsWords } from './reviewService';
import { buildWrittenProduceExercises } from '../utils/writtenProduceGenerator';

export async function getWrittenProduceExercises(settings) {
  const data = await getSrsWords('all');
  return buildWrittenProduceExercises(data.words || [], settings);
}

export async function getWrittenProduceWordPool() {
  const data = await getSrsWords('all');
  return data.words || [];
}
