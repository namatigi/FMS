import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/endpoints';
import { errorMessage } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { formatDateTime } from '../../lib/format';
import type { FiscalDevice, FiscalDeviceInput } from '../../types';
import { Badge, Card, ErrorState, Field, Loading } from '../../components/ui';

/**
 * The station's ZRA VSDC device: where the cloud signs this station's sales (direct mode, and edge
 * sales the station could not sign). Platform admins set it; the communication key is never shown.
 */
export default function FiscalDeviceTab({ stationId }: { stationId: string }) {
  const { hasRole } = useAuth();
  const canEdit = hasRole('platform_admin');
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['fiscal-device', stationId],
    queryFn: () => api.fiscalDevice(stationId),
  });
  const [baseUrl, setBaseUrl] = useState('');
  const [serial, setSerial] = useState('');
  const [key, setKey] = useState('');
  const [removeKey, setRemoveKey] = useState(false);
  const [ok, setOk] = useState<string | null>(null);

  const d = q.data;
  useEffect(() => {
    setBaseUrl(d?.base_url ?? '');
    setSerial(d?.device_serial ?? '');
    setKey('');
    setRemoveKey(false);
  }, [d?.base_url, d?.device_serial, d?.updated_at]);

  const done = (msg: string) => (next: FiscalDevice) => {
    qc.setQueryData(['fiscal-device', stationId], next);
    setOk(msg);
  };
  const save = useMutation({
    mutationFn: () => {
      const body: FiscalDeviceInput = {
        base_url: baseUrl.trim(),
        device_serial: serial.trim(),
      };
      if (removeKey) body.cmc_key = null;
      else if (key) body.cmc_key = key;
      return api.setFiscalDevice(stationId, body);
    },
    onSuccess: done('Saved. The cloud uses this device from the next sale it signs.'),
  });
  const remove = useMutation({
    mutationFn: () => api.removeFiscalDevice(stationId),
    onSuccess: done("Removed. The cloud uses the worker's environment settings again."),
  });

  if (q.isPending) return <Loading />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the ZRA device" />;
  const busy = save.isPending || remove.isPending;
  const urlOk = /^https?:\/\/\S+$/.test(baseUrl.trim());
  const error = save.error ?? remove.error;

  return (
    <Card
      title="ZRA device (VSDC)"
      subtitle={
        d!.connection_mode === 'direct'
          ? 'The cloud signs every sale at this station through this device.'
          : 'The station gateway signs sales; the cloud uses this device for sales the station could not sign.'
      }
    >
      <dl className="mini-dl device-dl">
        <dt>TPIN</dt>
        <dd className="code">{d!.tpin ?? '—'}</dd>
        <dt>Branch</dt>
        <dd className="code">{d!.branch_id}</dd>
        <dt>Device</dt>
        <dd>
          {d!.configured ? (
            <>
              <span className="code">{d!.device_serial}</span> at <span className="code">{d!.base_url}</span>{' '}
              <Badge tone={d!.has_cmc_key ? 'good' : 'neutral'}>{d!.has_cmc_key ? 'key set' : 'no key'}</Badge>
            </>
          ) : (
            <span className="muted">
              Not set for this station: the worker's environment settings are used (ZRA_VSDC_DEVICES or ZRA_VSDC_URL).
            </span>
          )}
        </dd>
        {d!.updated_at && (
          <>
            <dt>Updated</dt>
            <dd>{formatDateTime(d!.updated_at)}</dd>
          </>
        )}
      </dl>

      {canEdit && (
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            setOk(null);
            save.mutate();
          }}
        >
          <Field label="VSDC URL" error={baseUrl && !urlOk ? 'Enter an http:// or https:// address' : null}>
            {(id) => (
              <input id={id} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://vsdc.example.zm:8080" />
            )}
          </Field>
          <Field label="Device serial">{(id) => <input id={id} value={serial} onChange={(e) => setSerial(e.target.value)} />}</Field>
          <Field
            label="Communication key"
            hint={d!.has_cmc_key ? 'Leave blank to keep the stored key.' : 'Optional: the key ZRA issued for this device.'}
          >
            {(id) => (
              <input id={id} type="password" autoComplete="off" value={key} disabled={removeKey} onChange={(e) => setKey(e.target.value)} />
            )}
          </Field>
          {d!.has_cmc_key && (
            <div className="field field-check">
              <label>
                <input type="checkbox" checked={removeKey} onChange={(e) => setRemoveKey(e.target.checked)} /> Remove the stored key
              </label>
            </div>
          )}
          <div className="form-row">
            <button type="submit" className="btn btn-primary" disabled={busy || !urlOk || !serial.trim()}>
              {save.isPending ? 'Saving…' : 'Save device'}
            </button>
            {d!.configured && (
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy}
                onClick={() => {
                  if (window.confirm("Remove this station's ZRA device? The worker's environment settings will be used instead.")) {
                    setOk(null);
                    remove.mutate();
                  }
                }}
              >
                Remove
              </button>
            )}
          </div>
        </form>
      )}
      {ok && (
        <div className="alert alert-ok" role="status">
          {ok}
        </div>
      )}
      {error && (
        <div className="alert alert-error" role="alert">
          {errorMessage(error)}
        </div>
      )}
    </Card>
  );
}
