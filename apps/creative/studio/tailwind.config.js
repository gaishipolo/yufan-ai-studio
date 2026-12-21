import base from '../../../studio/tailwind.config.js';

export default {
  ...base,
  content: [
    './index.html',
    './src/**/*.{ts,tsx}',
    '../../../studio/src/**/*.{ts,tsx}',
  ],
};
