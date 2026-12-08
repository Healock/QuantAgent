import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { apiGet } from './apiClient';

const DisplayTimeZoneContext = createContext({ timezone: 'Asia/Shanghai', setTimezone: (_zone: string) => {} });

export function DisplayTimezoneProvider({ children }: { children: ReactNode }) {
  const [timezone, setTimezone] = useState('Asia/Shanghai');
  useEffect(() => {
    const controller = new AbortController();
    apiGet<{ display_timezone: string }>('/api/sys/config/display', { signal: controller.signal }).then(config => {
      if (!controller.signal.aborted && config?.display_timezone) {
        new Intl.DateTimeFormat('en', { timeZone: config.display_timezone });
        setTimezone(config.display_timezone);
      }
    }).catch(() => {});
    return () => controller.abort();
  }, []);
  return <DisplayTimeZoneContext.Provider value={{ timezone, setTimezone }}>{children}</DisplayTimeZoneContext.Provider>;
}

export const useDisplayTimezone = () => useContext(DisplayTimeZoneContext);
