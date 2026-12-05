// The precentis theme. `astryx experimental theme editor` wrote this file once and never changes it again.
// The checked settings live in precentis.settings.json and the generated precentis.settings.ts;
// change them with `astryx experimental theme editor set precentis ...`. Add your own changes below: they win over the settings.
import {defineTheme} from '@astryxdesign/core/theme';
import {precentisSettings} from './precentis.settings';

export const precentisTheme = defineTheme({
  extends: precentisSettings,
  name: 'precentis',
});
