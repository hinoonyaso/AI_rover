// Two entry points: the dashboard (/) and the robot screen (/hmi/, checklist 20). / 관제 화면과 본체 화면 두 진입점.
import {fileURLToPath} from 'node:url';

const here = path => fileURLToPath(new URL(path, import.meta.url));

export default {
  build: {rollupOptions: {input: {main: here('./index.html'), hmi: here('./hmi/index.html')}}},
};
