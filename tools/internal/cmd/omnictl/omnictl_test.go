package omnictl

import "testing"

func TestCommandMetadata(t *testing.T) {
	cmd := Command()
	if cmd.Name != "omnictl" {
		t.Errorf("Name = %q, want omnictl", cmd.Name)
	}
	if cmd.Run == nil {
		t.Errorf("Run is nil")
	}
}
