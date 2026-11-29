import React from 'react';
import { isOperator, useCurrentUser } from '../../../api/ApiContext';
import ForecourtScreen from '../../../screens/ForecourtScreen';
import HomeScreen from '../../../screens/HomeScreen';

/** First tab: the company dashboard, or the station forecourt for operators. */
export default function IndexTab() {
  const user = useCurrentUser();
  return isOperator(user) ? <ForecourtScreen /> : <HomeScreen />;
}
