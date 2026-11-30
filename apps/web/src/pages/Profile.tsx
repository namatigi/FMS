import { useRef } from 'react';
import { errorMessage } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Avatar } from '../components/Avatar';
import { Card, PageHeader } from '../components/ui';
import { useAvatar, useAvatarActions, useMe } from '../lib/avatar';
import { ROLE_LABELS } from '../types';

/** The signed-in user's profile: picture (shared with the mobile app), name, email and role. */
export default function Profile() {
  const { user } = useAuth();
  const me = useMe();
  const photo = useAvatar();
  const { set, remove } = useAvatarActions();
  const file = useRef<HTMLInputElement>(null);
  const u = me.data ?? user;
  const busy = set.isPending || remove.isPending;
  const error = set.error ?? remove.error;

  return (
    <>
      <PageHeader title="Profile" subtitle="Your picture shows here and in the mobile app" />
      <Card>
        <div className="profile">
          <Avatar name={u?.full_name || u?.email} src={photo} size={96} />
          <div className="profile-body">
            <div className="profile-name">{u?.full_name ?? '—'}</div>
            <div className="muted">{u?.email}</div>
            <div className="muted">{u ? ROLE_LABELS[u.role] : ''}</div>
            <div className="profile-actions">
              <input
                ref={file}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                hidden
                aria-label="Profile picture file"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = ''; // the same file can be picked again
                  if (f) set.mutate(f);
                }}
              />
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => file.current?.click()}>
                {set.isPending ? 'Uploading…' : photo ? 'Change picture' : 'Upload picture'}
              </button>
              {photo && (
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm('Remove your profile picture? Your initials will be shown instead.')) remove.mutate();
                  }}
                >
                  Remove picture
                </button>
              )}
            </div>
            <p className="muted small">JPEG, PNG or WebP. It is cropped to a square.</p>
            {error && (
              <div className="alert alert-error" role="alert">
                {errorMessage(error)}
              </div>
            )}
          </div>
        </div>
      </Card>
    </>
  );
}
