import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { api, type OutboxItem } from "../api";
import { Card, Empty, Loading, Segmented, Tw } from "../components/ui";
import type { TKey } from "../i18n";
import { useSession } from "../session";

type Filter = "all" | OutboxItem["channel"];
const CHANNEL_ICON: Record<OutboxItem["channel"], string> = { email: "✉", sms: "💬", discord: "🎮", telegram: "✈" };
const STATUS_KEY = { sent: "outbox.sent", outbox: "outbox.kept", failed: "outbox.failed" } as const satisfies Record<OutboxItem["status"], TKey>;
const KIND_KEY = { alert: "outbox.kind.alert", digest: "outbox.kind.digest", confirm: "outbox.kind.confirm", test: "outbox.kind.test" } as const satisfies Record<
  OutboxItem["kind"],
  TKey
>;

/** Contenu protégé (HTML d'un e-mail, carte PNG) : récupéré avec le jeton, affiché via une URL blob. */
function Preview({ item }: { item: OutboxItem }) {
  const { t } = useSession();
  const [html, setHtml] = useState<string | null>(null);
  const [img, setImg] = useState<string | null>(null);
  useEffect(() => {
    const urls: string[] = [];
    if (item.has_html) api.outboxBlob(item.id, "html").then((u) => (urls.push(u), setHtml(u))).catch(() => undefined);
    if (item.has_image) api.outboxBlob(item.id, "image.png").then((u) => (urls.push(u), setImg(u))).catch(() => undefined);
    return () => urls.forEach((u) => URL.revokeObjectURL(u));
  }, [item]);
  return (
    <div className="outbox-preview">
      {img && <img src={img} alt={t("outbox.card")} className="outbox-card" />}
      {/* iframe sans script ni ressource externe : l'e-mail est affiché tel qu'il serait reçu */}
      {html ? <iframe title={item.subject ?? "e-mail"} src={html} sandbox="" className="outbox-html" /> : <pre className="outbox-body">{item.body}</pre>}
    </div>
  );
}

/** Boîte d'envoi de démonstration (admin) : messages gardés faute de fournisseur, envoyés ou en échec. */
export function OutboxPage() {
  const { user, t, lang, ready } = useSession();
  const [filter, setFilter] = useState<Filter>("all");
  const [items, setItems] = useState<OutboxItem[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);

  useEffect(() => {
    if (!user?.is_admin) return;
    setItems(null);
    api
      .outbox(filter === "all" ? undefined : filter)
      .then(setItems)
      .catch(() => setItems([]));
  }, [filter, user]);

  if (!ready) return null;
  if (!user) return <Navigate to="/connexion" replace />;
  if (!user.is_admin) return <Navigate to="/" replace />;
  const fmt = (d: string) => new Intl.DateTimeFormat(lang === "fr" ? "fr-FR" : "en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(d));

  return (
    <div className="stack">
      <header>
        <h1>
          <Tw k="outbox.title" />
        </h1>
        <p className="muted">
          <Tw k="outbox.subtitle" block />
        </p>
      </header>
      <Card
        actions={
          <Segmented<Filter>
            value={filter}
            onChange={setFilter}
            label={t("outbox.channel")}
            options={[
              { value: "all", label: <Tw k="outbox.all" /> },
              { value: "email", label: <Tw k="outbox.email" /> },
              { value: "sms", label: "SMS" },
              { value: "discord", label: "Discord" },
              { value: "telegram", label: "Telegram" },
            ]}
          />
        }
      >
        {items === null ? (
          <Loading />
        ) : items.length === 0 ? (
          <Empty>{t("outbox.empty")}</Empty>
        ) : (
          <ul className="outbox-list">
            {items.map((o) => (
              <li key={o.id} className={open === o.id ? "open" : ""}>
                <button type="button" className="outbox-row" aria-expanded={open === o.id} onClick={() => setOpen(open === o.id ? null : o.id)}>
                  <span className="outbox-icon" aria-hidden="true">
                    {CHANNEL_ICON[o.channel]}
                  </span>
                  <span className="grow">
                    <b className="ellipsis">{o.subject ?? o.body.split("\n")[0]}</b>
                    <span className="muted small ellipsis">
                      {o.recipient} · <Tw k={KIND_KEY[o.kind]} /> · {fmt(o.created_at)}
                    </span>
                  </span>
                  <span className={`status-pill ${o.status}`} title={o.detail ?? undefined}>
                    <Tw k={STATUS_KEY[o.status]} />
                  </span>
                </button>
                {open === o.id && <Preview item={o} />}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
