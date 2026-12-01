import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/App';

const ad = {
  ad_id: 'AD-0042', ad_name: 'Honest everyday care', campaign: 'November launch',
  format: 'video', hook: 'Care that fits your everyday.', launched_on: '2026-11-12',
  spend: 10000, revenue: 62500, impressions: 100000, clicks: 4200, purchases: 4,
  roas: 6.25, ctr: 0.042, cpp: 2500,
};
const citation = {
  id: 'chunk-1', upload_id: 'upload-1', filename: 'guide.txt', label: 'Lines 3-5',
  text: 'Use a warm, direct voice. Avoid guarantees and exaggerated claims.',
  page: null, line_start: 3, line_end: 5,
};
const createdAt = '2026-12-02T09:00:00Z';
const conversation = { id: 'conversation-1', title: 'Saved campaign chat', created_at: createdAt };
const archived = { id: 'conversation-2', title: 'Earlier context', created_at: createdAt };
const trace = {
  trace_id: 'trace-turn-1', name: 'chat.turn', latency_ms: 1420, cost_usd: 0.00032,
  input_tokens: 110, output_tokens: 40,
};
const traceDetail = {
  ...trace,
  spans: [
    { id: 'root-span', parent_id: null, kind: 'turn', name: 'chat.turn', inputs: { message: 'Top ROAS ads' }, outputs: { answer: 'Grounded answer' }, latency_ms: 1420, input_tokens: 0, output_tokens: 0, cost_usd: 0 },
    { id: 'model-span', parent_id: 'root-span', kind: 'llm', name: 'synthesize', inputs: { evidence_ids: ['chunk-1'] }, outputs: { answer: 'grounded-answer', cited_ids: ['chunk-1'] }, latency_ms: 900, input_tokens: 110, output_tokens: 40, cost_usd: 0.00032 },
  ],
};

type TestMessage = { id: string; role: string; content: string; created_at: string; ads?: typeof ad[]; citations?: typeof citation[]; trace_id?: string };
type TestUpload = { id: string; filename: string; status: string; chunks_count: number; error?: string };
let state: {
  conversations: typeof conversation[];
  messages: Record<string, TestMessage[]>;
  uploads: TestUpload[];
  traces: typeof trace[];
  chatError: string;
  healthError: string;
  pollReady: boolean;
  failUpload: boolean;
};
let fetchMock: ReturnType<typeof vi.fn>;

function response(body: unknown, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => structuredClone(body) } as Response;
}

beforeEach(() => {
  state = {
    conversations: [conversation, archived],
    messages: { [conversation.id]: [], [archived.id]: [{ id: 'old-answer', role: 'assistant', content: 'A saved answer survives a server restart.', created_at: createdAt }] },
    uploads: [], traces: [], chatError: '', healthError: '', pollReady: false, failUpload: false,
  };
  fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const method = init?.method || 'GET';
    if (input === '/api/health') {
      if (state.healthError) return response({ detail: state.healthError }, 503);
      return response({ status: 'ok', provider: 'gemini', model: 'test-model', configured: true, mode: 'live', reference_date: '2026-12-02', ads: { count: 48, spend: 10000, revenue: 62500, purchases: 4, roas: 6.25, ctr: 0.042 } });
    }
    if (input === '/api/ads') return response([ad]);
    if (input === '/api/conversations' && method === 'POST') {
      const created = { id: 'new-conversation', title: 'New conversation', created_at: createdAt };
      state.conversations.unshift(created); state.messages[created.id] = [];
      return response(created, 201);
    }
    if (input === '/api/conversations') return response(state.conversations);
    if (input.endsWith('/messages')) {
      const id = input.split('/')[3];
      return response(state.messages[id] || []);
    }
    if (input.endsWith('/uploads') && method === 'POST') {
      const form = init?.body as FormData;
      const file = form.get('file') as File;
      const upload = { id: 'upload-1', filename: file.name, status: 'queued', chunks_count: 0 };
      state.uploads.unshift(upload);
      return response(upload, 202);
    }
    if (input.endsWith('/uploads')) {
      if (state.pollReady) state.uploads.forEach(upload => { upload.status = state.failUpload ? 'failed' : 'ready'; upload.chunks_count = state.failUpload ? 0 : 2; if (state.failUpload) upload.error = 'This PDF contains no extractable text.'; });
      return response(state.uploads);
    }
    if (input.endsWith('/traces')) return response(state.traces);
    if (input === '/api/traces/trace-turn-1') return response(traceDetail);
    if (input.endsWith('/chat') && method === 'POST') {
      if (state.chatError) return response({ detail: state.chatError }, 503);
      const question = JSON.parse(init?.body as string).message;
      const id = input.split('/')[3];
      const assistant = { id: 'answer-1', role: 'assistant', content: 'The selected ad has the highest ROAS. Its hook follows the uploaded guide.', created_at: createdAt, ads: [ad], citations: [citation], trace_id: trace.trace_id };
      state.messages[id] = [
        ...(state.messages[id] || []),
        { id: 'question-1', role: 'user', content: question, created_at: createdAt },
        assistant,
      ];
      state.traces = [trace];
      return response({ message: assistant, trace_id: trace.trace_id, ads: [ad], citations: [citation], cost_usd: trace.cost_usd });
    }
    throw new Error(`Unhandled mocked API request: ${method} ${input}`);
  });
  vi.stubGlobal('fetch', fetchMock);
});

it('discloses ephemeral preview storage and the server-advertised upload limit', async () => {
  const normal = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
    if (input === '/api/health') {
      return response({ provider: 'gemini', model: 'test-model', configured: true, mode: 'live',
        storage_mode: 'ephemeral', max_upload_bytes: 3 * 1024 * 1024, reference_date: '2026-12-02',
        ads: { count: 48, spend: 10000, revenue: 62500, purchases: 4, roas: 6.25, ctr: 0.042 } });
    }
    return normal(input, init);
  });
  render(<App/>);
  expect(await screen.findByText(/Temporary preview: conversations/)).toBeVisible();
  expect(screen.getByText(/PDF or TXT.*3 MB/)).toBeInTheDocument();
  expect(screen.queryByText('Local, persistent storage')).not.toBeInTheDocument();
});

async function boot() {
  render(<App/>);
  await screen.findByRole('heading', { name: 'What will you create next?' });
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Message Copilot' })).toBeEnabled());
  return userEvent.setup();
}

async function ask(user: ReturnType<typeof userEvent.setup>, question = 'Which ads lead ROAS and follow the brand guide?') {
  await user.type(screen.getByRole('textbox', { name: 'Message Copilot' }), question);
  await user.click(screen.getByRole('button', { name: 'Send message' }));
  await screen.findByText('The selected ad has the highest ROAS. Its hook follows the uploaded guide.');
}

describe('Creative Copilot interactions', () => {
  it('boots with the saved workspace and keeps the empty welcome view at the top', async () => {
    await boot();
    expect(screen.getByText('Gemini configured')).toBeInTheDocument();
    expect(screen.getByText('Reference date: 2026-12-02')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Find your strongest performers/ })).toBeVisible();
    expect(localStorage.getItem('copilot-conversation')).toBe(conversation.id);
    expect(HTMLElement.prototype.scrollIntoView).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledWith('/api/health', undefined);
  });

  it('restores the selected conversation and can create a fresh one', async () => {
    localStorage.setItem('copilot-conversation', archived.id);
    render(<App/>);
    await screen.findByText('A saved answer survives a server restart.');
    expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalled();
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: /New conversation/ }));
    await screen.findByRole('heading', { name: 'What will you create next?' });
    expect(localStorage.getItem('copilot-conversation')).toBe('new-conversation');
    expect(screen.queryByText('A saved answer survives a server restart.')).not.toBeInTheDocument();
  });

  it('uploads a document as multipart data and polls its queued-to-ready status', async () => {
    const user = await boot();
    const file = new File(['Brand voice: be warm and direct.'], 'guide.txt', { type: 'text/plain' });
    await user.upload(screen.getByLabelText('Choose PDF or text file'), file);
    await screen.findByText('Waiting to process');
    const request = fetchMock.mock.calls.find(([path, init]) => path.endsWith('/uploads') && init?.method === 'POST');
    expect(request?.[1].body).toBeInstanceOf(FormData);
    expect((request?.[1].body as FormData).get('file')).toBe(file);
    state.pollReady = true;
    await screen.findByText('Ready · 2 passages', {}, { timeout: 5000 });
    expect(screen.getByText('guide.txt')).toBeVisible();
    expect(screen.queryByText('Waiting to process')).not.toBeInTheDocument();
  });

  it('shows actionable background processing errors instead of a ready status', async () => {
    const user = await boot();
    await user.upload(screen.getByLabelText('Choose PDF or text file'), new File(['bad PDF'], 'scan.pdf', { type: 'application/pdf' }));
    await screen.findByText('Waiting to process');
    state.pollReady = true; state.failUpload = true;
    await screen.findByText('Processing failed', {}, { timeout: 5000 });
    expect(screen.getByText('This PDF contains no extractable text.')).toBeVisible();
  });

  it('renders the answer, exact SQL metric values, expandable source excerpts and model trace', async () => {
    const user = await boot();
    await ask(user);
    expect(screen.getByRole('cell', { name: '6.25×' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '4.20%' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'PKR 2,500' })).toBeInTheDocument();
    expect(screen.getByText('AD-0042 · video')).toBeInTheDocument();
    expect(screen.getByText(citation.text)).not.toBeVisible();
    await user.click(screen.getByText('guide.txt'));
    expect(screen.getByText(citation.text)).toBeVisible();
    expect(screen.getByText('Lines 3-5')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Inspect this answer' }));
    const dialog = await screen.findByRole('dialog', { name: 'Follow the evidence.' });
    expect(within(dialog).getByText('110')).toBeInTheDocument();
    expect(within(dialog).getByText('40')).toBeInTheDocument();
    expect(within(dialog).getByText('$0.00032')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: /llm synthesize/ }));
    expect(within(dialog).getByRole('heading', { name: 'Inputs' })).toBeInTheDocument();
    expect(within(dialog).getByRole('heading', { name: 'Outputs' })).toBeInTheDocument();
    expect(within(dialog).getByText(/"evidence_ids"/)).toHaveTextContent('chunk-1');
    expect(within(dialog).getByText(/"grounded-answer"/)).toHaveTextContent('cited_ids');
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('preserves the question when the server reports a provider error', async () => {
    const user = await boot();
    state.chatError = 'Gemini rejected this API key. Update GEMINI_API_KEY and restart.';
    const question = 'Which ads performed best?';
    await user.type(screen.getByRole('textbox', { name: 'Message Copilot' }), question);
    await user.click(screen.getByRole('button', { name: 'Send message' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(state.chatError);
    expect(screen.getByRole('textbox', { name: 'Message Copilot' })).toHaveValue(question);
    expect(screen.queryByText('The selected ad has the highest ROAS. Its hook follows the uploaded guide.')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send message' })).toBeEnabled();
  });

  it('rejects unsupported files before making an upload request', async () => {
    await boot();
    fireEvent.change(screen.getByLabelText('Choose PDF or text file'), { target: { files: [new File(['payload'], 'script.exe')] } });
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a PDF or plain text (.txt) file.');
    expect(fetchMock.mock.calls.some(([path, init]) => path.endsWith('/uploads') && init?.method === 'POST')).toBe(false);
  });

  it('lets the user retry a failed initial connection', async () => {
    state.healthError = 'The backend is starting. Try again.';
    render(<App/>);
    expect(await screen.findByRole('alert')).toHaveTextContent(state.healthError);
    state.healthError = '';
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    await screen.findByRole('heading', { name: 'What will you create next?' });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('filters the ad library without changing the stored dataset', async () => {
    const user = await boot();
    await user.click(screen.getByRole('button', { name: /Ad library/ }));
    expect(screen.getByRole('cell', { name: 'November launch' })).toBeInTheDocument();
    await user.type(screen.getByRole('textbox', { name: 'Search ads' }), 'no matching ad');
    expect(screen.getByText('No creatives match your search.')).toBeVisible();
    await user.clear(screen.getByRole('textbox', { name: 'Search ads' }));
    expect(screen.getByRole('cell', { name: 'November launch' })).toBeInTheDocument();
    expect(state.conversations).toHaveLength(2);
  });

  it('makes document status available from the narrow-screen context control', async () => {
    const user = await boot();
    await user.click(screen.getByRole('button', { name: /Context 0/ }));
    expect(screen.getByRole('button', { name: 'Close conversation context' })).toBeInTheDocument();
    expect(document.querySelector('.context-panel')).toHaveClass('context-is-open');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Close context' })); });
    expect(document.querySelector('.context-panel')).not.toHaveClass('context-is-open');
  });
});
