import {createRoot} from 'react-dom/client';
import {Provider} from '@gravity-ui/uikit';

import '@gravity-ui/uikit/styles/fonts.css';
import '@gravity-ui/uikit/styles/styles.css';
import '@/core/styles/global.scss';

import {App} from './App';

const root = document.getElementById('root');
if (!root) {
    throw new Error('Missing application root');
}

createRoot(root).render(
    <Provider theme="light" lang="ru">
        <App />
    </Provider>,
);
