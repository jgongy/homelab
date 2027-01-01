package omnictl

import "testing"

func TestIsOfflineOmnictl(t *testing.T) {
	tests := []struct {
		args []string
		want bool
	}{
		{args: nil, want: true},
		{args: []string{"--help"}, want: true},
		{args: []string{"-h"}, want: true},
		{args: []string{"help", "cluster"}, want: true},
		{args: []string{"version"}, want: true},
		{args: []string{"get", "clusters"}, want: false},
		{args: []string{"cluster", "template", "status"}, want: false},
	}
	for _, tc := range tests {
		if got := isOfflineOmnictl(tc.args); got != tc.want {
			t.Errorf("isOfflineOmnictl(%v) = %v, want %v", tc.args, got, tc.want)
		}
	}
}
