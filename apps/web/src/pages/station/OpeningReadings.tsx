import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { errorMessage, request } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { formatDateTime, formatLitres } from '../../lib/format';
import { Card, Loading } from '../../components/ui';

/** A configured nozzle and its opening meter reading (null when none was recorded). */
export interface NozzleBaseline {
  pump_no: number;
  nozzle_no: number;
  total_volume_l: number | string | null;
  total_amount: number | string | null;
  read_at: string | null;
  note: string | null;
  recorded_at: string | null;
  recorded_by_name: string | null;
}

const path = (stationId: string) => `/stations/${stationId}/nozzle-baselines`;
const key = (n: Pick<NozzleBaseline, 'pump_no' | 'nozzle_no'>) => `${n.pump_no}/${n.nozzle_no}`;

/**
 * Opening meter readings (volume totalisers): recorded at commissioning, or when a meter is
 * replaced or reset. The cloud checks each nozzle's next sale against it, so fuel dispensed before
 * the first recorded sale is flagged like any later gap.
 */
export default function OpeningReadings({ stationId }: { stationId: string }) {
  const { hasRole } = useAuth();
  const canEdit = hasRole('owner', 'manager', 'platform_admin');
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['nozzle-baselines', stationId], queryFn: () => request<NozzleBaseline[]>(path(stationId)) });
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [ok, setOk] = useState<string | null>(null);

  const entered = Object.entries(draft).filter(([, v]) => v.trim() !== '');
  const invalid = entered.some(([, v]) => !(Number(v) >= 0));
  const save = useMutation({
    mutationFn: () =>
      request<NozzleBaseline[]>(path(stationId), {
        method: 'PUT',
        body: {
          readings: entered.map(([k, v]) => {
            const [pump_no, nozzle_no] = k.split('/').map(Number);
            return { pump_no, nozzle_no, total_volume_l: Number(v) };
          }),
        },
      }),
    onSuccess: (rows) => {
      qc.setQueryData(['nozzle-baselines', stationId], rows);
      setDraft({});
      setOk(`Saved ${entered.length} reading${entered.length === 1 ? '' : 's'}. Each nozzle's next sale is checked against it.`);
    },
  });

  if (q.isPending) return <Loading />;
  if (q.isError || !q.data.length) return null; // no configured nozzles: nothing to record

  return (
    <Card
      title="Opening meter readings"
      subtitle="Record what each nozzle's volume meter shows at commissioning, or after a meter is replaced or reset. Fuel dispensed before the first recorded sale is then flagged."
    >
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          setOk(null);
          save.mutate();
        }}
      >
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Pump</th>
                <th scope="col">Nozzle</th>
                <th scope="col" className="ta-right">
                  Recorded reading
                </th>
                <th scope="col">Read at</th>
                {canEdit && <th scope="col">New reading (L)</th>}
              </tr>
            </thead>
            <tbody>
              {q.data.map((n) => (
                <tr key={key(n)}>
                  <td>{n.pump_no}</td>
                  <td>{n.nozzle_no}</td>
                  <td className="ta-right">{n.total_volume_l != null ? formatLitres(Number(n.total_volume_l)) : <span className="muted">not recorded</span>}</td>
                  <td>
                    {n.read_at ? formatDateTime(n.read_at) : '—'}
                    {n.recorded_by_name ? <span className="muted"> · {n.recorded_by_name}</span> : null}
                  </td>
                  {canEdit && (
                    <td>
                      <input
                        aria-label={`New reading for pump ${n.pump_no} nozzle ${n.nozzle_no}`}
                        inputMode="decimal"
                        value={draft[key(n)] ?? ''}
                        onChange={(e) => setDraft((d) => ({ ...d, [key(n)]: e.target.value }))}
                        style={{ width: 140 }}
                      />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {canEdit && (
          <div className="form-row">
            <span className="muted small">Read the volume meter on the pump display. Leave a row blank to keep its reading.</span>
            <div className="spacer" />
            <button type="submit" className="btn btn-primary" disabled={save.isPending || !entered.length || invalid}>
              {save.isPending ? 'Saving…' : 'Save readings'}
            </button>
          </div>
        )}
        {invalid && <div className="error-text">Enter a number of litres, 0 or more.</div>}
        {ok && (
          <div className="alert alert-ok" role="status">
            {ok}
          </div>
        )}
        {save.isError && (
          <div className="alert alert-error" role="alert">
            {errorMessage(save.error)}
          </div>
        )}
      </form>
    </Card>
  );
}
