import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatPage } from './ChatPage';

type Handler = (path: string, body: Record<string, unknown>) => unknown;

function mockApi(handler: Handler) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    if (path === '/api/chat/bootstrap') {
      return Promise.resolve(new Response(JSON.stringify({ history: [], commands: [{ label: 'Review', command: '/review' }] })));
    }
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
    return Promise.resolve(new Response(JSON.stringify(handler(path, body))));
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function reply(message: string, extra: Record<string, unknown> = {}) {
  return { type: 'reply', message, pending_action: null, ...extra };
}

function renderChat() {
  render(
    <MemoryRouter>
      <ChatPage />
    </MemoryRouter>
  );
}

describe('ChatPage', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it('sends a message and renders the markdown reply', async () => {
    const fetchMock = mockApi(() => reply('**Passivation** is a film:\n\n1. chromium\n2. oxygen'));
    renderChat();
    const user = userEvent.setup();

    await user.type(await screen.findByPlaceholderText(/ask a question/i), 'what is passivation?{Enter}');

    expect(await screen.findByText('Passivation')).toHaveProperty('tagName', 'STRONG');
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    expect(fetchMock).toHaveBeenCalledWith('/api/chat', expect.objectContaining({ method: 'POST' }));
  });

  it('fills the composer from a quick command', async () => {
    mockApi(() => reply('ok'));
    renderChat();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: 'Review' }));

    expect(screen.getByPlaceholderText(/ask a question/i)).toHaveValue('/review');
  });

  it('confirms a pending action and shows the result', async () => {
    const pending = { action: 'add_concept', params: { title: 'Snell' } };
    mockApi((path) =>
      path === '/api/chat'
        ? { type: 'pending_confirm', message: 'Track it?', pending_action: pending }
        : reply('✅ Added Snell')
    );
    renderChat();
    const user = userEvent.setup();

    await user.type(await screen.findByPlaceholderText(/ask a question/i), 'light bends{Enter}');
    expect(await screen.findByText(/waiting for your decision: add concept/i)).toBeInTheDocument();
    expect(JSON.parse(window.sessionStorage.getItem('ino-pending-action') || '{}')).toEqual(pending);

    await user.click(screen.getByRole('button', { name: 'Confirm' }));

    expect(await screen.findByText('✅ Added Snell')).toBeInTheDocument();
    expect(screen.queryByText(/waiting for your decision/i)).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem('ino-pending-action')).toBeNull();
  });

  it('runs a proposal decision and removes only that item', async () => {
    const button = (label: string, ids: string[]) => ({
      label,
      style: 'primary',
      ui_effect: 'remove_item',
      action: { kind: 'apply_proposal_actions', proposal_id: 3, proposal_item_ids: ids },
    });
    const fetchMock = mockApi((path) =>
      path === '/api/chat'
        ? reply('Proposals:', {
            actions: [
              {
                type: 'proposal_review',
                title: 'Taxonomy proposals',
                items: [
                  { id: 'taxonomy-0', label: 'Rename A', buttons: [button('Approve', ['taxonomy-0'])] },
                  { id: 'taxonomy-1', label: 'Rename B', buttons: [button('Approve', ['taxonomy-1'])] },
                ],
              },
            ],
          })
        : reply('Applied.')
    );
    renderChat();
    const user = userEvent.setup();

    await user.type(await screen.findByPlaceholderText(/ask a question/i), '/reorganize{Enter}');
    await user.click((await screen.findAllByRole('button', { name: 'Approve' }))[0]);

    await waitFor(() => expect(screen.queryByText('Rename A')).not.toBeInTheDocument());
    expect(screen.getByText('Rename B')).toBeInTheDocument();
    const actionCall = fetchMock.mock.calls.find(([path]) => String(path) === '/api/chat/action');
    expect(JSON.parse(String(actionCall?.[1]?.body))).toEqual({ action: button('Approve', ['taxonomy-0']).action });
  });

  it('dismisses follow-up buttons without calling the server', async () => {
    const fetchMock = mockApi(() =>
      reply('Nice!', { actions: [{ type: 'button_group', buttons: [{ label: 'Done', action: { kind: 'dismiss' } }] }] })
    );
    renderChat();
    const user = userEvent.setup();

    await user.type(await screen.findByPlaceholderText(/ask a question/i), 'answer{Enter}');
    await user.click(await screen.findByRole('button', { name: 'Done' }));

    await waitFor(() => expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument());
    expect(fetchMock.mock.calls.some(([path]) => String(path) === '/api/chat/action')).toBe(false);
  });
});
