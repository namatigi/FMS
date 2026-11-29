import { useLocalSearchParams } from 'expo-router';
import React from 'react';
import { ShiftDetailScreen } from '../../../screens/ShiftScreen';

export default function ShiftRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <ShiftDetailScreen id={String(id)} />;
}
