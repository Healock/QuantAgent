// Adapted from NapCat WebUI utils/terminal.ts (MIT, bietiaop).
import { LogLevel } from './log';

export const colorizeLogLevelWithTag = (content: string, level: string) => {
  let _content = content;
  switch (level) {
    case LogLevel.SUCCESS:
    case LogLevel.DEBUG:
      _content = `\x1b[32m${content}\x1b[0m`;
      break;
    case LogLevel.INFO:
      _content = `\x1b[30m${content}\x1b[0m`;
      break;
    case LogLevel.WARN:
      _content = `\x1b[33m${content}\x1b[0m`;
      break;
    case LogLevel.ERROR:
      _content = `\x1b[31m${content}\x1b[0m`;
      break;
    case LogLevel.FATAL:
      _content = `\x1b[31m${content}\x1b[0m`;
      break;
    default:
      _content = `\x1b[30m${content}\x1b[0m`;
  }
  return _content;
};
