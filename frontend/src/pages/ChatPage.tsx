import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { PageIntro } from '@/components/PageIntro';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { confirmPending, declinePending, fetchBootstrap, runChatAction, sendChat } from '../api';
import type { ActionBlock, ButtonAction, ChatAction, ChatEnvelope } from '../types';

type Message = {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  error?: boolean;
  actions?: ActionBlock[];
};

type PendingAction = { action?: string; message?: string; params?: Record<string, unknown> };

const PENDING_KEY = 'ino-pending-action';
const ACTION_LABELS: Record<string, string> = {
  add_concept: 'add concept',
  suggest_topic: 'add topic',
  preference_update: 'preference update',
};

function loadPending(): PendingAction | null {
  try {
    return JSON.parse(window.sessionStorage.getItem(PENDING_KEY) || 'null') as PendingAction | null;
  } catch {
    return null;
  }
}

function savePending(action: PendingAction | null) {
  try {
    if (action) {
      window.sessionStorage.setItem(PENDING_KEY, JSON.stringify(action));
    } else {
      window.sessionStorage.removeItem(PENDING_KEY);
    }
  } catch {
    // Storage can be unavailable (private mode); the pending action just isn't restored.
  }
}

function Markdown({ content }: { content: string }) {
  return (
    <div className="chat-markdown space-y-3 text-sm leading-7">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
    </div>
  );
}

function MessageBubble({ message }: { message: Message }) {
  if (message.role === 'user') {
    return (
      <div className="max-w-[90%] whitespace-pre-wrap rounded-[28px] bg-sky-500 px-4 py-3 text-sm text-slate-950">
        {message.content}
      </div>
    );
  }
  const tone = message.error
    ? 'border-red-500/30 bg-red-500/12 text-red-100'
    : 'border-white/10 bg-slate-900/80 text-slate-100';
  return (
    <div className={`max-w-[90%] rounded-[28px] border px-4 py-3 ${tone}`} role={message.error ? 'alert' : undefined}>
      <Markdown content={message.content} />
    </div>
  );
}

function Buttons({ buttons, busy, onClick }: { buttons: ButtonAction[]; busy: boolean; onClick: (b: ButtonAction) => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      {buttons.map((button, index) => (
        <Button
          disabled={busy}
          key={index}
          onClick={() => onClick(button)}
          size="sm"
          type="button"
          variant={button.style === 'primary' ? 'default' : 'secondary'}
        >
          {button.label}
        </Button>
      ))}
    </div>
  );
}

/** Quiz choices, quiz follow-ups and taxonomy proposals attached to a reply. */
function ActionBlocks({ blocks, busy, onRun }: { blocks: ActionBlock[]; busy: boolean; onRun: (a: ChatAction) => Promise<boolean> }) {
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const hide = (key: string) => setHidden((current) => new Set(current).add(key));

  async function click(button: ButtonAction, blockKey: string, itemKey?: string) {
    if (!(await onRun(button.action))) {
      return;
    }
    const removeItem = itemKey && (button.ui_effect ?? 'remove_item') === 'remove_item';
    hide(removeItem ? itemKey : blockKey);
  }

  return (
    <div className="space-y-3 pt-3">
      {blocks.map((block, index) => {
        const blockKey = String(index);
        if (hidden.has(blockKey)) {
          return null;
        }
        if (block.type === 'proposal_review') {
          const items = block.items.filter((item) => !hidden.has(`${index}:${item.id}`));
          if (!items.length) {
            return null;
          }
          return (
            <div className="space-y-3 rounded-[24px] border border-white/10 bg-slate-900/65 p-4" key={blockKey}>
              <div className="text-sm font-semibold text-white">{block.title}</div>
              {items.map((item) => (
                <div className="space-y-2 rounded-[18px] border border-white/8 bg-slate-950/55 p-3" key={item.id}>
                  <div className="text-sm text-slate-100">{item.label}</div>
                  <Buttons busy={busy} buttons={item.buttons} onClick={(b) => void click(b, blockKey, `${index}:${item.id}`)} />
                </div>
              ))}
              {block.bulk_buttons?.length ? (
                <Buttons busy={busy} buttons={block.bulk_buttons} onClick={(b) => void click(b, blockKey)} />
              ) : null}
            </div>
          );
        }
        const buttons = block.type === 'button_group' ? block.buttons : block.choices;
        return (
          <div className="space-y-2 rounded-[24px] border border-white/10 bg-slate-900/65 p-4" key={blockKey}>
            {block.title ? <div className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-300">{block.title}</div> : null}
            <Buttons busy={busy} buttons={buttons} onClick={(b) => void click(b, blockKey)} />
          </div>
        );
      })}
    </div>
  );
}

function useChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [commands, setCommands] = useState<Array<{ label: string; command: string }>>([]);
  const [pending, setPending] = useState<PendingAction | null>(loadPending);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const nextId = useRef(0);

  const add = (message: Omit<Message, 'id'>) =>
    setMessages((current) => [...current, { ...message, id: nextId.current++ }]);

  useEffect(() => {
    void fetchBootstrap().then((data) => {
      setMessages(data.history.map((entry) => ({ id: nextId.current++, role: entry.role === 'user' ? 'user' : 'assistant', content: entry.content })));
      setCommands(data.commands);
    });
  }, []);

  function updatePending(action: PendingAction | null) {
    setPending(action);
    savePending(action);
  }

  function apply(response: ChatEnvelope) {
    if (response.clear_history) {
      setMessages([]);
    }
    if (response.message) {
      add({ role: 'assistant', content: response.message, error: response.type === 'error', actions: response.actions });
    }
    updatePending(response.type === 'pending_confirm' ? (response.pending_action as PendingAction) : null);
  }

  async function run(label: string, task: () => Promise<ChatEnvelope>): Promise<boolean> {
    setBusy(true);
    setStatus(label);
    try {
      apply(await task());
      return true;
    } catch (error) {
      add({ role: 'assistant', content: (error as Error).message, error: true });
      return false;
    } finally {
      setBusy(false);
      setStatus('');
    }
  }

  async function send(text: string) {
    add({ role: 'user', content: text });
    await run('Thinking...', () => sendChat(text));
  }

  async function resolvePending(confirm: boolean) {
    if (!pending) {
      return;
    }
    const label = ACTION_LABELS[pending.action ?? ''] ?? pending.action ?? 'action';
    add({ role: 'user', content: `${confirm ? 'Confirmed' : 'Declined'}: ${label}` });
    await run(confirm ? 'Confirming...' : 'Declining...', () => (confirm ? confirmPending(pending) : declinePending(pending)));
  }

  async function runAction(action: ChatAction) {
    if (action.kind === 'dismiss') {
      return true;
    }
    return run('Working...', () => runChatAction(action));
  }

  return { messages, commands, pending, busy, status, send, resolvePending, runAction };
}

export function ChatPage() {
  const { messages, commands, pending, busy, status, send, resolvePending, runAction } = useChat();
  const [draft, setDraft] = useState('');
  const threadRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const thread = threadRef.current;
    if (thread) {
      thread.scrollTop = thread.scrollHeight;
    }
  }, [messages, pending]);

  async function submit() {
    const text = draft.trim();
    if (!text || busy) {
      return;
    }
    setDraft('');
    await send(text);
    inputRef.current?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <section className="grid h-full min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-5">
      <PageIntro
        eyebrow="Assistant"
        title="Chat"
        description="Ask questions, get quizzed, and approve what gets added to your knowledge base."
        aside={<Badge variant="muted">{commands.length} quick commands</Badge>}
      />

      <div className="flex min-h-0 flex-col gap-4">
        <Card className="min-h-0 flex-1 overflow-hidden">
          <CardContent className="h-full p-0">
            <div ref={threadRef} className="app-scrollbar flex h-full flex-col gap-4 overflow-y-auto bg-background/35 p-4 sm:p-5">
              {messages.length ? (
                messages.map((message) => (
                  <div className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`} key={message.id}>
                    <div className="space-y-2">
                      <MessageBubble message={message} />
                      {message.actions?.length ? <ActionBlocks blocks={message.actions} busy={busy} onRun={runAction} /> : null}
                    </div>
                  </div>
                ))
              ) : (
                <div className="rounded-[24px] border border-dashed border-border px-4 py-6 text-sm text-muted-foreground">
                  No messages yet. Ask something, or try /review.
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        {pending ? (
          <Card className="shrink-0 border-amber-400/25 bg-amber-400/8">
            <CardContent className="flex flex-wrap items-center justify-between gap-3 py-4">
              <span className="text-sm text-amber-50">
                Waiting for your decision: {ACTION_LABELS[pending.action ?? ''] ?? pending.action}
              </span>
              <div className="flex gap-2">
                <Button disabled={busy} onClick={() => void resolvePending(true)}>
                  Confirm
                </Button>
                <Button disabled={busy} onClick={() => void resolvePending(false)} variant="secondary">
                  Decline
                </Button>
              </div>
            </CardContent>
          </Card>
        ) : null}

        <Card className="shrink-0">
          <CardContent className="space-y-3 py-4">
            <div className="flex flex-wrap gap-2">
              {commands.map((item) => (
                <Button
                  className="rounded-full"
                  disabled={busy}
                  key={item.command}
                  onClick={() => {
                    setDraft(item.command);
                    inputRef.current?.focus();
                  }}
                  size="sm"
                  variant="secondary"
                >
                  {item.label}
                </Button>
              ))}
            </div>
            <form
              className="flex flex-col gap-3 sm:flex-row sm:items-end"
              onSubmit={(event) => {
                event.preventDefault();
                void submit();
              }}
            >
              <textarea
                className="min-h-[3.5rem] w-full flex-1 resize-y rounded-3xl border border-border bg-background/70 px-4 py-3 text-sm text-foreground outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/20"
                disabled={busy}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={onKeyDown}
                placeholder="Ask a question, request a quiz, or tell me what you want to learn..."
                ref={inputRef}
                rows={2}
                value={draft}
              />
              <Button disabled={busy} type="submit">
                {busy ? status || 'Working...' : 'Send'}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
