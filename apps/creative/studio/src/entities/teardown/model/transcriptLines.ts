import type { ReportTranscriptLine } from './types';

/** 逐句台词当前显示的说话人标签：人工标签优先，其次声线、供应商说话人。 */
export function lineSpeakerLabel(line: ReportTranscriptLine): string {
  return (line.speakerLabel || line.voice || line.speaker || '').trim();
}
